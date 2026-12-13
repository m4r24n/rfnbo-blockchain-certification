from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, Header, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from web3 import Web3
from dotenv import load_dotenv
import json
import os
import requests
import datetime
import sqlite3
from typing import Optional, List, Dict, Any
from pathlib import Path
import pandas as pd

# E1_350_BATCH_BACKEND_INTEGRATION_V1
from e1_runtime import gate as e1_gate

# =========================
# Load environment variables
# =========================
load_dotenv()

RPC_URL = os.getenv("RPC_URL")
PRIVATE_KEY = os.getenv("PRIVATE_KEY")
CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS")
ACCOUNT_ADDRESS = os.getenv("ACCOUNT_ADDRESS")

# Local IPFS endpoints
IPFS_API_URL = os.getenv("IPFS_API_URL", "http://127.0.0.1:5001/api/v0/add")
IPFS_GATEWAY_URL = os.getenv("IPFS_GATEWAY_URL", "http://127.0.0.1:8080/ipfs")

# Simple auth tokens
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "admin-token-dev")
PRODUCER_TOKEN = os.getenv("PRODUCER_TOKEN", "producer-token-dev")
AUDITOR_TOKEN = os.getenv("AUDITOR_TOKEN", "auditor-token-dev")

# Demo login credentials
DEMO_ADMIN_EMAIL = os.getenv("DEMO_ADMIN_EMAIL", "admin@example.com")
DEMO_ADMIN_PASSWORD = os.getenv("DEMO_ADMIN_PASSWORD", "admin123")
DEMO_PRODUCER_EMAIL = os.getenv("DEMO_PRODUCER_EMAIL", "producer@example.com")
DEMO_PRODUCER_PASSWORD = os.getenv("DEMO_PRODUCER_PASSWORD", "producer123")
DEMO_AUDITOR_EMAIL = os.getenv("DEMO_AUDITOR_EMAIL", "auditor@example.com")
DEMO_AUDITOR_PASSWORD = os.getenv("DEMO_AUDITOR_PASSWORD", "auditor123")

# Dataset paths
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

if not RPC_URL or not CONTRACT_ADDRESS or not ACCOUNT_ADDRESS:
    raise RuntimeError("Missing required env vars: RPC_URL, CONTRACT_ADDRESS, ACCOUNT_ADDRESS")

# =========================
# FastAPI app + CORS
# =========================
app = FastAPI()

origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================
# Web3 setup
# =========================
w3 = Web3(Web3.HTTPProvider(RPC_URL))

if not w3.is_connected():
    raise RuntimeError("Web3 is not connected. Check RPC_URL / internet / provider key.")

with open("contract_abi.json") as f:
    abi = json.load(f)["abi"]

try:
    CONTRACT_ADDRESS = Web3.to_checksum_address(CONTRACT_ADDRESS)
except Exception:
    raise RuntimeError("CONTRACT_ADDRESS is invalid / not checksum-able")

try:
    ACCOUNT_ADDRESS = Web3.to_checksum_address(ACCOUNT_ADDRESS)
except Exception:
    raise RuntimeError("ACCOUNT_ADDRESS is invalid / not checksum-able")

contract = w3.eth.contract(address=CONTRACT_ADDRESS, abi=abi)

# =========================
# SQLite: persistent history
# =========================
DB_PATH = os.getenv("DB_PATH", "h2_traceability.db")


def db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = db_connect()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS certificates (
            certificate_id TEXT PRIMARY KEY,
            producer TEXT,
            certifier TEXT,
            ipfs_hash TEXT,
            carbon_intensity INTEGER,
            issued_at INTEGER,
            status INTEGER,
            revoke_reason TEXT,
            tx_hash TEXT,
            updated_at INTEGER
        )
        """
    )
    conn.commit()
    conn.close()


# =========================
# In-memory dataset store
# =========================
participants_df = pd.DataFrame()
renewable_installations_df = pd.DataFrame()
batches_df = pd.DataFrame()
documents_df = pd.DataFrame()
compliance_evaluations_df = pd.DataFrame()
dataset_certificates_df = pd.DataFrame()
events_df = pd.DataFrame()


def normalize_bool_columns(df: pd.DataFrame) -> pd.DataFrame:
    for col in df.columns:
        if df[col].dtype == object:
            lowered = df[col].astype(str).str.strip().str.lower()
            if lowered.isin(["true", "false"]).all():
                df[col] = lowered.map({"true": True, "false": False})
    return df


def load_csv_if_exists(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    df = normalize_bool_columns(df)
    return df


def load_dataset() -> None:
    global participants_df
    global renewable_installations_df
    global batches_df
    global documents_df
    global compliance_evaluations_df
    global dataset_certificates_df
    global events_df

    participants_df = load_csv_if_exists(DATA_DIR / "participants.csv")
    renewable_installations_df = load_csv_if_exists(DATA_DIR / "renewable_installations.csv")
    batches_df = load_csv_if_exists(DATA_DIR / "rfnbo_hydrogen_batches.csv")
    documents_df = load_csv_if_exists(DATA_DIR / "documents.csv")
    compliance_evaluations_df = load_csv_if_exists(DATA_DIR / "compliance_evaluations.csv")
    dataset_certificates_df = load_csv_if_exists(DATA_DIR / "certificates.csv")
    events_df = load_csv_if_exists(DATA_DIR / "events.csv")
    # E1 research-mode dataset: do not import the thesis's stored decisions.
    # Validation is computed from raw inputs and aligned hourly modelled data.
    e1_outcomes = e1_gate.validate_all()
    e1_rows = []
    for raw in e1_gate.list_batches():
        row = dict(raw)
        row['production_timestamp'] = row['production_end_utc']
        row['producer_id'] = ''  # Hypothetical research batch, no real producer wallet.
        row['decision'] = 'Approved' if e1_outcomes[row['batch_id']]['eligible'] else 'Rejected'
        e1_rows.append(row)
    batches_df = pd.DataFrame(e1_rows)
    compliance_evaluations_df = pd.DataFrame()
    dataset_certificates_df = pd.DataFrame()
    documents_df = pd.DataFrame(columns=['batch_id'])
    events_df = pd.DataFrame(columns=['batch_id'])


@app.on_event("startup")
def on_startup():
    init_db()
    load_dataset()


# =========================
# Helpers
# =========================
def status_to_text(code: int) -> str:
    if code == 0:
        return "ACTIVE"
    if code == 1:
        return "REVOKED"
    if code == 2:
        return "EXPIRED"
    return "UNKNOWN"


def to_checksum_address(addr: str) -> str:
    try:
        return Web3.to_checksum_address(addr)
    except Exception:
        raise HTTPException(status_code=400, detail=f"Invalid Ethereum address: {addr}")


def validate_certificate_id(cid: str) -> str:
    if not cid or not cid.strip():
        raise HTTPException(status_code=400, detail="certificateId is required")
    if len(cid) > 64:
        raise HTTPException(status_code=400, detail="certificateId too long (max 64 chars)")
    return cid.strip()


def validate_carbon_intensity(ci: int) -> int:
    try:
        ci_int = int(ci)
    except Exception:
        raise HTTPException(status_code=400, detail="carbonIntensity must be an integer")

    if ci_int < 0 or ci_int > 10_000_000:
        raise HTTPException(status_code=400, detail="carbonIntensity out of acceptable range")
    return ci_int


def now_unix() -> int:
    return int(datetime.datetime.now(tz=datetime.timezone.utc).timestamp())



# E2: estimate gas under the connected network's active rules.
import time as e2_time
import math as e2_math

def e2_estimated_gas(function, sender):
    estimated = int(function.estimate_gas({"from": sender}))
    return e2_math.ceil(estimated * 1.25)

def e2_elapsed_ms(start):
    return round(
        (e2_time.perf_counter_ns() - start) / 1e6, 6
    )

def wait_receipt_if_requested(tx_hash_bytes, wait_for_receipt: bool, receipt_timeout: int):
    if not wait_for_receipt:
        return None
    try:
        receipt = w3.eth.wait_for_transaction_receipt(
            tx_hash_bytes, timeout=receipt_timeout, poll_latency=2
        )
        return {
            "transactionHash": receipt["transactionHash"].hex(),
            "status": int(receipt["status"]),
            "blockNumber": int(receipt["blockNumber"]),
            "gasUsed": int(receipt["gasUsed"]),
        }
    except Exception as e:
        return {"error": f"Could not fetch receipt yet: {str(e)}"}


def upsert_certificate_row(
    certificate_id: str,
    producer: Optional[str],
    certifier: Optional[str],
    ipfs_hash: Optional[str],
    carbon_intensity: Optional[int],
    issued_at: Optional[int],
    status: Optional[int],
    revoke_reason: Optional[str],
    tx_hash: Optional[str],
):
    conn = db_connect()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO certificates (
            certificate_id, producer, certifier, ipfs_hash, carbon_intensity,
            issued_at, status, revoke_reason, tx_hash, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(certificate_id) DO UPDATE SET
            producer=COALESCE(excluded.producer, certificates.producer),
            certifier=COALESCE(excluded.certifier, certificates.certifier),
            ipfs_hash=COALESCE(excluded.ipfs_hash, certificates.ipfs_hash),
            carbon_intensity=COALESCE(excluded.carbon_intensity, certificates.carbon_intensity),
            issued_at=COALESCE(excluded.issued_at, certificates.issued_at),
            status=COALESCE(excluded.status, certificates.status),
            revoke_reason=COALESCE(excluded.revoke_reason, certificates.revoke_reason),
            tx_hash=COALESCE(excluded.tx_hash, certificates.tx_hash),
            updated_at=excluded.updated_at
        """,
        (
            certificate_id,
            producer,
            certifier,
            ipfs_hash,
            carbon_intensity,
            issued_at,
            status,
            revoke_reason,
            tx_hash,
            now_unix(),
        ),
    )
    conn.commit()
    conn.close()


def bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value == 1
    if isinstance(value, float):
        return value == 1.0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def row_to_dict(row: pd.Series) -> Dict[str, Any]:
    data = row.to_dict()
    for k, v in data.items():
        if pd.isna(v):
            data[k] = None
    return data


def get_batch_row_or_404(batch_id: str) -> pd.Series:
    if batches_df.empty:
        raise HTTPException(status_code=500, detail="Dataset not loaded. Put CSV files into backend/data/")
    rows = batches_df.loc[batches_df["batch_id"] == batch_id]
    if rows.empty:
        raise HTTPException(status_code=404, detail="Batch not found")
    return rows.iloc[0]


def evaluate_batch_compliance(batch: Dict[str, Any]) -> Dict[str, Any]:
    # Re-evaluate at request time; never accept a stored CSV approval label.
    result = e1_gate.evaluate(str(batch.get('batch_id', '')))
    if result is None:
        raise HTTPException(status_code=404, detail='No matching frozen E1 research batch')
    return {'eligible': result['eligible'],
            'failures': result['failures'].split(';') if result['failures'] else [],
            'e1_details': result,
            'e1_scope': 'controlled synthetic RFNBO-style evaluation; not legal certification'}


def get_participant_address(participant_id: str) -> Optional[str]:
    if participants_df.empty:
        return None
    if "participant_id" not in participants_df.columns or "blockchain_address" not in participants_df.columns:
        return None

    rows = participants_df.loc[participants_df["participant_id"] == participant_id]
    if rows.empty:
        return None

    addr = rows.iloc[0].get("blockchain_address")
    if pd.isna(addr) or addr is None:
        return None
    return str(addr)


def generate_certificate_id_from_batch(batch: Dict[str, Any]) -> str:
    batch_id = str(batch["batch_id"]).strip()
    return f"CERT-{batch_id}"


def derive_carbon_intensity_from_batch(batch: Dict[str, Any]) -> int:
    result = e1_gate.evaluate(str(batch.get('batch_id', '')))
    if result is None:
        raise HTTPException(status_code=404, detail='Batch missing from frozen E1 inputs')
    # Fixed-point units: milli-(gCO2eq/MJ). E.g. 28.2 g/MJ -> 28200.
    return int(result['carbon_intensity_milli_gco2eq_mj'])


# =========================
# Simple Role Auth (Bearer tokens)
# =========================
def get_role_from_bearer(authorization: Optional[str]) -> str:
    if not authorization:
        return "GUEST"
    if not authorization.startswith("Bearer "):
        return "GUEST"

    token = authorization.replace("Bearer ", "").strip()

    if token == ADMIN_TOKEN:
        return "ADMIN"
    if token == PRODUCER_TOKEN:
        return "PRODUCER"
    if token == AUDITOR_TOKEN:
        return "AUDITOR"
    return "GUEST"


def require_roles(allowed: List[str]):
    def _dep(authorization: Optional[str] = Header(default=None)):
        role = get_role_from_bearer(authorization)
        if role not in allowed:
            raise HTTPException(status_code=401, detail=f"Unauthorized. Role required: {allowed}")
        return role
    return _dep


# =========================
# Schemas
# =========================
class LoginRequest(BaseModel):
    role: str
    email: str
    password: str


class LoginResponse(BaseModel):
    success: bool
    role: str
    token: str


class RevokeRequest(BaseModel):
    certificateId: str
    reason: str


class BatchCertifyRequest(BaseModel):
    ipfsHash: str
    producerAddress: Optional[str] = None
    certificateId: Optional[str] = None


# =========================
# Basic endpoints
# =========================
@app.get("/")
def root():
    return {"message": "Backend is running!"}


@app.get("/debug_env")
def debug_env():
    return {
        "RPC_URL": RPC_URL,
        "ACCOUNT_ADDRESS": ACCOUNT_ADDRESS,
        "CONTRACT_ADDRESS": CONTRACT_ADDRESS,
        "IPFS_API_URL": IPFS_API_URL,
        "IPFS_GATEWAY_URL": IPFS_GATEWAY_URL,
        "DB_PATH": DB_PATH,
        "DATA_DIR": str(DATA_DIR),
        "CONNECTED": w3.is_connected(),
        "CHAIN_ID": w3.eth.chain_id,
        "dataset_loaded": {
            "participants": len(participants_df),
            "installations": len(renewable_installations_df),
            "batches": len(batches_df),
            "documents": len(documents_df),
            "evaluations": len(compliance_evaluations_df),
            "dataset_certificates": len(dataset_certificates_df),
            "events": len(events_df),
        },
    }


@app.post("/auth/login", response_model=LoginResponse)
def auth_login(payload: LoginRequest):
    role = payload.role.strip().lower()

    if role == "admin" and payload.email == DEMO_ADMIN_EMAIL and payload.password == DEMO_ADMIN_PASSWORD:
        return {"success": True, "role": "ADMIN", "token": ADMIN_TOKEN}
    if role == "producer" and payload.email == DEMO_PRODUCER_EMAIL and payload.password == DEMO_PRODUCER_PASSWORD:
        return {"success": True, "role": "PRODUCER", "token": PRODUCER_TOKEN}
    if role == "auditor" and payload.email == DEMO_AUDITOR_EMAIL and payload.password == DEMO_AUDITOR_PASSWORD:
        return {"success": True, "role": "AUDITOR", "token": AUDITOR_TOKEN}

    raise HTTPException(status_code=401, detail="Invalid credentials")


# =========================
# Dataset endpoints
# =========================
@app.get("/batches")
def get_batches(
    decision: Optional[str] = None,
    producer_id: Optional[str] = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    if batches_df.empty:
        raise HTTPException(status_code=500, detail="Dataset not loaded. Put CSV files into backend/data/")

    df = batches_df.copy()

    if decision:
        df = df.loc[df["decision"] == decision]

    if producer_id:
        df = df.loc[df["producer_id"] == producer_id]

    df = df.sort_values(by="production_timestamp", ascending=False)
    paged = df.iloc[offset: offset + limit]

    return [row_to_dict(row) for _, row in paged.iterrows()]


@app.get("/batches/{batch_id}")
def get_batch(batch_id: str):
    row = get_batch_row_or_404(batch_id)
    batch = row_to_dict(row)

    dataset_certificate = None
    if not dataset_certificates_df.empty and "batch_id" in dataset_certificates_df.columns:
        cert_rows = dataset_certificates_df.loc[dataset_certificates_df["batch_id"] == batch_id]
        if not cert_rows.empty:
            dataset_certificate = row_to_dict(cert_rows.iloc[0])

    return {
        "batch": batch,
        "dataset_certificate": dataset_certificate,
    }


@app.get("/batches/{batch_id}/documents")
def get_batch_documents(batch_id: str):
    _ = get_batch_row_or_404(batch_id)

    if documents_df.empty:
        return []

    rows = documents_df.loc[documents_df["batch_id"] == batch_id]
    return [row_to_dict(row) for _, row in rows.iterrows()]


@app.get("/batches/{batch_id}/events")
def get_batch_events(batch_id: str):
    _ = get_batch_row_or_404(batch_id)

    if events_df.empty:
        return {"events": []}

    rows = events_df.loc[events_df["batch_id"] == batch_id]
    return {"events": [row_to_dict(row) for _, row in rows.iterrows()]}


@app.get("/batches/{batch_id}/evaluation")
def get_batch_evaluation(batch_id: str):
    row = get_batch_row_or_404(batch_id)
    batch = row_to_dict(row)

    stored_eval = None
    if not compliance_evaluations_df.empty and "batch_id" in compliance_evaluations_df.columns:
        eval_rows = compliance_evaluations_df.loc[compliance_evaluations_df["batch_id"] == batch_id]
        if not eval_rows.empty:
            stored_eval = row_to_dict(eval_rows.iloc[0])

    computed = evaluate_batch_compliance(batch)

    return {
        "batch_id": batch_id,
        "stored_evaluation": stored_eval,
        "computed_evaluation": computed,
    }


@app.post("/batches/{batch_id}/certify")
async def certify_batch(
    batch_id: str,
    payload: BatchCertifyRequest,
    wait_for_receipt: bool = Query(True),
    receipt_timeout: int = Query(180),
    role: str = Depends(require_roles(["ADMIN"])),
):
    e2_start = e2_time.perf_counter_ns()
    e2_timings = {}
    if not PRIVATE_KEY:
        raise HTTPException(status_code=503, detail='Signing key unavailable')
    if not payload.ipfsHash or not payload.ipfsHash.strip():
        raise HTTPException(status_code=400, detail='ipfsHash is required')
    # The E1 model has no producer wallets: caller must provide one explicitly.
    if not payload.producerAddress:
        raise HTTPException(status_code=400, detail='producerAddress is required for E1 research batches')
    e2_validation = e2_time.perf_counter_ns()
    raw = e1_gate.get_batch(batch_id)
    if raw is None:
        raise HTTPException(status_code=404, detail='E1 research batch not found')
    decision = e1_gate.evaluate(batch_id)
    e2_timings['validation_ms'] = e2_elapsed_ms(e2_validation)
    if not decision['eligible']:
        return {'success': False, 'submitted': False, 'confirmed': False,
                'eligible': False, 'batch_id': batch_id,
                'failures': decision['failures'].split(';') if decision['failures'] else [],
                'message': 'E1 rule gate rejected the batch; no blockchain transaction was submitted.'}
    producer_addr = to_checksum_address(payload.producerAddress)
    certificate_id = validate_certificate_id(
        payload.certificateId.strip() if payload.certificateId else generate_certificate_id_from_batch(raw))
    carbon_intensity = int(decision['carbon_intensity_milli_gco2eq_mj'])
    ipfs_hash = payload.ipfsHash.strip()
    issuer = ACCOUNT_ADDRESS
    try:
        signer_address = w3.eth.account.from_key(PRIVATE_KEY).address
    except Exception:
        raise HTTPException(status_code=503, detail='Cannot load transaction signer')
    if signer_address.lower() != issuer.lower():
        raise HTTPException(status_code=503, detail='Configured signer does not match ACCOUNT_ADDRESS')
    conn = db_connect()
    try:
        existing = conn.execute('SELECT certificate_id FROM certificates WHERE certificate_id = ?',
                                (certificate_id,)).fetchone()
    finally:
        conn.close()
    if existing:
        raise HTTPException(status_code=409, detail='Certificate ID already indexed')
    # E3 multi-sender nonce concurrency remains out of scope for this E1 patch.
    e2_build = e2_time.perf_counter_ns()
    nonce = w3.eth.get_transaction_count(issuer, 'pending')
    fn = contract.functions.issueCertificate(
        certificate_id, producer_addr, ipfs_hash, carbon_intensity)
    gas_limit = e2_estimated_gas(fn, issuer)
    tx = fn.build_transaction(
        {'from': issuer, 'nonce': nonce, 'gas': gas_limit,
         'gasPrice': w3.eth.gas_price})
    signed_tx = w3.eth.account.sign_transaction(tx, private_key=PRIVATE_KEY)
    e2_timings['build_sign_ms'] = e2_elapsed_ms(e2_build)
    e2_send = e2_time.perf_counter_ns()
    tx_hash_bytes = w3.eth.send_raw_transaction(signed_tx.raw_transaction)
    e2_timings['submission_ms'] = e2_elapsed_ms(e2_send)
    tx_hash = tx_hash_bytes.hex()
    e2_wait = e2_time.perf_counter_ns()
    receipt = wait_receipt_if_requested(tx_hash_bytes, wait_for_receipt, receipt_timeout)
    e2_timings['receipt_wait_ms'] = e2_elapsed_ms(e2_wait)
    e2_timings['send_to_receipt_ms'] = e2_elapsed_ms(e2_send)
    e2_timings['gas_limit'] = gas_limit
    if receipt is None or 'error' in receipt:
        return {'success': False, 'submitted': True, 'confirmed': False,
                'eligible': True, 'batch_id': batch_id, 'transaction_hash': tx_hash,
                'receipt': receipt, 'message': 'Submitted; confirmation not yet established. No active DB record written.'}
    if int(receipt.get('status', 0)) != 1:
        return {'success': False, 'submitted': True, 'confirmed': False,
                'eligible': True, 'batch_id': batch_id, 'transaction_hash': tx_hash,
                'receipt': receipt, 'message': 'Transaction reverted; no active DB record written.'}
    # Only a receipt reporting status=1 can create an ACTIVE local index row.
    e2_db = e2_time.perf_counter_ns()
    upsert_certificate_row(certificate_id=certificate_id, producer=producer_addr,
        certifier=issuer, ipfs_hash=ipfs_hash, carbon_intensity=carbon_intensity,
        issued_at=now_unix(), status=0, revoke_reason='', tx_hash=tx_hash)
    e2_timings['sqlite_ms'] = e2_elapsed_ms(e2_db)
    e2_timings['handler_total_ms'] = e2_elapsed_ms(e2_start)
    return {'success': True, 'submitted': True, 'confirmed': True,
            'e2_timings': e2_timings,
            'eligible': True, 'batch_id': batch_id,
            'certificate': {'certificateId': certificate_id, 'producer': producer_addr,
                'certifier': issuer, 'ipfsHash': ipfs_hash,
                'carbonIntensity': carbon_intensity,
                'carbonIntensityUnit': 'gCO2eq/MJ x 1000',
                'sourceBatchId': batch_id,
                'ghgSavingsPercent': decision['ghg_savings_percent']},
            'transaction_hash': tx_hash, 'receipt': receipt}


# =========================
# IPFS upload
# =========================
@app.post("/upload_to_ipfs/")
async def upload_to_ipfs(file: UploadFile = File(...)):
    e2_start = e2_time.perf_counter_ns()
    content = await file.read()
    files = {"file": (file.filename, content)}

    try:
        response = requests.post(IPFS_API_URL, files=files, timeout=60)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"IPFS API not reachable: {str(e)}")

    if response.status_code != 200:
        raise HTTPException(status_code=500, detail=f"IPFS upload failed: {response.text}")

    ipfs_data = response.json()
    ipfs_hash = ipfs_data.get("Hash")
    if not ipfs_hash:
        raise HTTPException(status_code=500, detail="IPFS response missing Hash")

    return {
        "ipfs_hash": ipfs_hash,
        "e2_timings": {
            "ipfs_handler_ms": e2_elapsed_ms(e2_start)
        },
        "ipfs_url": f"{IPFS_GATEWAY_URL}/{ipfs_hash}",
    }


# =========================
# Setup certifier (protected)
# =========================
@app.post("/setup_certifier/")
async def setup_certifier(
    wait_for_receipt: bool = Query(False),
    receipt_timeout: int = Query(180),
    role: str = Depends(require_roles(["ADMIN"])),
):
    if not PRIVATE_KEY:
        raise HTTPException(status_code=500, detail="PRIVATE_KEY missing in env")

    acct = ACCOUNT_ADDRESS
    nonce = w3.eth.get_transaction_count(acct)

    tx = contract.functions.addCertifier(acct).build_transaction(
        {
            "from": acct,
            "nonce": nonce,
            "gas": 200000,
            "gasPrice": w3.eth.gas_price,
        }
    )

    signed_tx = w3.eth.account.sign_transaction(tx, private_key=PRIVATE_KEY)
    tx_hash_bytes = w3.eth.send_raw_transaction(signed_tx.raw_transaction)

    receipt = wait_receipt_if_requested(tx_hash_bytes, wait_for_receipt, receipt_timeout)

    return {
        "success": True,
        "tx_hash": tx_hash_bytes.hex(),
        "certifier_added": acct,
        "receipt": receipt,
    }


# =========================
# Issue Certificate (manual route, kept for compatibility)
# =========================
@app.post("/issue_certificate/")
async def issue_certificate(
    certificateId: str,
    producer: str,
    ipfsHash: str,
    carbonIntensity: int,
    wait_for_receipt: bool = Query(False),
    receipt_timeout: int = Query(180),
    role: str = Depends(require_roles(["ADMIN", "PRODUCER"])),
):
    # The legacy manual path bypassed all batch-specific rule validation.
    raise HTTPException(status_code=410,
        detail='Manual issuance disabled. Use /batches/{batch_id}/certify with E1 eligibility checks.')


# =========================
# RAW Get Certificate
# =========================
@app.get("/get_certificate/")
async def get_certificate(certificateId: str):
    cid = validate_certificate_id(certificateId)
    arr = contract.functions.getCertificate(cid).call()
    return {"certificate": arr}


# =========================
# PRETTY Get Certificate
# =========================
@app.get("/get_certificate_pretty/")
async def get_certificate_pretty(certificateId: str):
    cid = validate_certificate_id(certificateId)
    arr = contract.functions.getCertificate(cid).call()

    certificate = {
        "certificateId": arr[0],
        "certifier": arr[2],
        "producer": arr[1],
        "ipfsHash": arr[3],
        "carbonIntensity": arr[4],
        "issuedAt": arr[5],
        "status": arr[6],
        "revokeReason": arr[7],
    }

    if not certificate["certificateId"]:
        return {"success": False, "error": "Certificate not found."}

    issued_at_iso = datetime.datetime.fromtimestamp(
        int(certificate["issuedAt"]), tz=datetime.timezone.utc
    ).isoformat()

    status_text = status_to_text(int(certificate["status"]))
    ipfs_url = f"{IPFS_GATEWAY_URL}/{certificate['ipfsHash']}"

    qr_payload = {
        "certificateId": certificate["certificateId"],
        "status": status_text,
        "ipfsHash": certificate["ipfsHash"],
        "producer": certificate["producer"],
        "issuedAt": issued_at_iso,
    }

    conn = db_connect()
    row = conn.execute(
        "SELECT tx_hash, updated_at FROM certificates WHERE certificate_id = ?",
        (cid,),
    ).fetchone()
    conn.close()

    db_info = None
    if row:
        db_info = {
            "tx_hash": row["tx_hash"],
            "updated_at": row["updated_at"],
            "updated_at_iso": datetime.datetime.fromtimestamp(
                row["updated_at"], tz=datetime.timezone.utc
            ).isoformat()
            if row["updated_at"]
            else None,
        }

    return {
        "success": True,
        "certificate": {
            **certificate,
            "statusText": status_text,
            "issuedAtIso": issued_at_iso,
            "ipfsUrl": ipfs_url,
        },
        "status_text": status_text,
        "ipfs_url": ipfs_url,
        "qr_payload": qr_payload,
        "db": db_info,
    }


# =========================
# Public Verify endpoint
# =========================
@app.get("/verify/{certificateId}")
async def verify_certificate_public(certificateId: str):
    data = await get_certificate_pretty(certificateId)
    if not data.get("success"):
        return {"success": False, "valid": False, "error": data.get("error", "Not found")}

    cert = data["certificate"]
    valid = cert["statusText"] == "ACTIVE"
    return {
        "success": True,
        "valid": valid,
        "summary": {
            "certificateId": cert["certificateId"],
            "status": cert["statusText"],
            "producer": cert["producer"],
            "issuedAt": cert["issuedAtIso"],
            "ipfsUrl": cert["ipfsUrl"],
        },
        "qr_payload": data["qr_payload"],
    }


# =========================
# Revoke Certificate
# =========================
@app.post("/revoke_certificate/")
async def revoke_certificate(
    payload: RevokeRequest,
    wait_for_receipt: bool = Query(True),
    receipt_timeout: int = Query(180),
    role: str = Depends(require_roles(["ADMIN", "AUDITOR"])),
):
    e2_start = e2_time.perf_counter_ns()
    e2_timings = {}
    if not PRIVATE_KEY:
        raise HTTPException(status_code=503, detail='Signing key unavailable')
    cid = validate_certificate_id(payload.certificateId)
    reason = (payload.reason or '').strip()
    if not reason:
        raise HTTPException(status_code=400, detail='reason is required')
    issuer = ACCOUNT_ADDRESS
    e2_build = e2_time.perf_counter_ns()
    nonce = w3.eth.get_transaction_count(issuer, 'pending')
    fn = contract.functions.revokeCertificate(cid, reason)
    gas_limit = e2_estimated_gas(fn, issuer)
    tx = fn.build_transaction(
        {'from': issuer, 'nonce': nonce, 'gas': gas_limit,
         'gasPrice': w3.eth.gas_price})
    signed_tx = w3.eth.account.sign_transaction(tx, private_key=PRIVATE_KEY)
    e2_timings['build_sign_ms'] = e2_elapsed_ms(e2_build)
    e2_send = e2_time.perf_counter_ns()
    tx_hash_bytes = w3.eth.send_raw_transaction(signed_tx.raw_transaction)
    e2_timings['submission_ms'] = e2_elapsed_ms(e2_send)
    tx_hash = tx_hash_bytes.hex()
    e2_wait = e2_time.perf_counter_ns()
    receipt = wait_receipt_if_requested(tx_hash_bytes, wait_for_receipt, receipt_timeout)
    e2_timings['receipt_wait_ms'] = e2_elapsed_ms(e2_wait)
    e2_timings['send_to_receipt_ms'] = e2_elapsed_ms(e2_send)
    e2_timings['gas_limit'] = gas_limit
    if receipt is None or 'error' in receipt:
        return {'success': False, 'submitted': True, 'confirmed': False,
                'tx_hash': tx_hash, 'receipt': receipt,
                'message': 'Revocation submitted; local status unchanged until confirmed.'}
    if int(receipt.get('status', 0)) != 1:
        return {'success': False, 'submitted': True, 'confirmed': False,
                'tx_hash': tx_hash, 'receipt': receipt,
                'message': 'Revocation reverted; local status unchanged.'}
    e2_db = e2_time.perf_counter_ns()
    upsert_certificate_row(certificate_id=cid, producer=None, certifier=None,
        ipfs_hash=None, carbon_intensity=None, issued_at=None,
        status=1, revoke_reason=reason, tx_hash=tx_hash)
    e2_timings['sqlite_ms'] = e2_elapsed_ms(e2_db)
    e2_timings['handler_total_ms'] = e2_elapsed_ms(e2_start)
    return {'success': True, 'submitted': True, 'confirmed': True,
            'e2_timings': e2_timings,
            'tx_hash': tx_hash, 'receipt': receipt}


# =========================
# Audit Events (on-chain)
# =========================
def _safe_hex(v: Any) -> Any:
    try:
        if isinstance(v, (bytes, bytearray)):
            return "0x" + bytes(v).hex()
    except Exception:
        pass
    return v


def _serialize_event(evt: Dict[str, Any]) -> Dict[str, Any]:
    args = dict(evt.get("args", {}))
    args = {k: _safe_hex(v) for k, v in args.items()}

    return {
        "event": evt.get("event"),
        "transactionHash": evt.get("transactionHash").hex() if evt.get("transactionHash") else None,
        "blockNumber": evt.get("blockNumber"),
        "logIndex": evt.get("logIndex"),
        "args": args,
    }


@app.get("/audit_events/")
async def audit_events(
    fromBlock: Optional[int] = None,
    toBlock: Optional[int] = None,
    limit: int = Query(200, ge=1, le=1000),
    role: str = Depends(require_roles(["ADMIN", "AUDITOR"])),
):
    latest = w3.eth.block_number
    if toBlock is None:
        toBlock = latest

    if fromBlock is None:
        fromBlock = max(0, toBlock - 50_000)

    events: List[Dict[str, Any]] = []

    try:
        events += contract.events.CertificateIssued().get_logs(from_block=fromBlock, to_block=toBlock)
    except Exception:
        pass

    try:
        events += contract.events.CertificateRevoked().get_logs(from_block=fromBlock, to_block=toBlock)
    except Exception:
        pass

    try:
        events += contract.events.RoleGranted().get_logs(from_block=fromBlock, to_block=toBlock)
    except Exception:
        pass

    try:
        events += contract.events.RoleRevoked().get_logs(from_block=fromBlock, to_block=toBlock)
    except Exception:
        pass

    events_sorted = sorted(
        events,
        key=lambda e: (e.get("blockNumber", 0), e.get("logIndex", 0)),
        reverse=True,
    )[: int(limit)]

    return {
        "success": True,
        "fromBlock": fromBlock,
        "toBlock": toBlock,
        "count": len(events_sorted),
        "events": [_serialize_event(e) for e in events_sorted],
    }


# =========================
# Certificate search + list
# =========================
@app.get("/certificates")
def list_certificates(
    certificateId: Optional[str] = None,
    producer: Optional[str] = None,
    status: Optional[int] = None,
    date_from: Optional[int] = None,
    date_to: Optional[int] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    role: str = Depends(require_roles(["ADMIN", "AUDITOR"])),
):
    where = []
    params: List[Any] = []

    if certificateId:
        where.append("certificate_id LIKE ?")
        params.append(f"%{certificateId.strip()}%")

    if producer:
        where.append("producer LIKE ?")
        params.append(f"%{producer.strip()}%")

    if status is not None:
        where.append("status = ?")
        params.append(int(status))

    if date_from is not None:
        where.append("issued_at >= ?")
        params.append(int(date_from))

    if date_to is not None:
        where.append("issued_at <= ?")
        params.append(int(date_to))

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    sql = f"""
        SELECT certificate_id, producer, certifier, ipfs_hash, carbon_intensity,
               issued_at, status, revoke_reason, tx_hash, updated_at
        FROM certificates
        {where_sql}
        ORDER BY updated_at DESC
        LIMIT ? OFFSET ?
    """

    params.extend([limit, offset])

    conn = db_connect()
    rows = conn.execute(sql, params).fetchall()

    count_sql = f"SELECT COUNT(*) as cnt FROM certificates {where_sql}"
    cnt = conn.execute(count_sql, params[:-2]).fetchone()["cnt"]
    conn.close()

    items = []
    for r in rows:
        items.append(
            {
                "certificateId": r["certificate_id"],
                "producer": r["producer"],
                "certifier": r["certifier"],
                "ipfsHash": r["ipfs_hash"],
                "carbonIntensity": r["carbon_intensity"],
                "issuedAt": r["issued_at"],
                "issuedAtIso": datetime.datetime.fromtimestamp(r["issued_at"], tz=datetime.timezone.utc).isoformat()
                if r["issued_at"]
                else None,
                "status": r["status"],
                "statusText": status_to_text(r["status"]) if r["status"] is not None else None,
                "revokeReason": r["revoke_reason"],
                "txHash": r["tx_hash"],
                "updatedAt": r["updated_at"],
            }
        )

    return {
        "success": True,
        "total": cnt,
        "limit": limit,
        "offset": offset,
        "items": items,
    }