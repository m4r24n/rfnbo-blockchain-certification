import { useMemo, useState } from "react";
import "./App.css";
import toast from "react-hot-toast";
import { QRCodeCanvas } from "qrcode.react";

// =====================
// Config
// =====================
const API_BASE = "http://localhost:8000";
const IPFS_GATEWAY = "http://localhost:8080/ipfs";

// =====================
// Helpers
// =====================
function mapStatus(code) {
  if (code === 0) return "ACTIVE";
  if (code === 1) return "REVOKED";
  if (code === 2) return "EXPIRED";
  return "UNKNOWN";
}

function statusColor(code) {
  if (code === 0) return "status-badge status-active";
  if (code === 1) return "status-badge status-revoked";
  if (code === 2) return "status-badge status-expired";
  return "status-badge";
}

function normalizeRole(role) {
  const r = (role || "").toUpperCase().trim();
  if (r === "ADMIN") return "ADMIN";
  if (r === "PRODUCER") return "PRODUCER";
  if (r === "AUDITOR") return "AUDITOR";
  return "";
}

async function safeReadJson(res) {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

function getErrorMessage(res, data) {
  if (data?.detail) return data.detail;
  if (data?.error) return data.error;
  if (typeof data === "string") return data;
  return `Request failed (${res.status})`;
}

export default function App() {
  // ---------- GLOBAL UI ----------
  const [currentTab, setCurrentTab] = useState("dashboard");

  // ---------- AUTH ----------
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [authRole, setAuthRole] = useState("");
  const [authToken, setAuthToken] = useState("");

  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginRole, setLoginRole] = useState("Admin");

  // ---------- UPLOAD ----------
  const [file, setFile] = useState(null);
  const [uploadResponse, setUploadResponse] = useState(null);

  // ---------- BATCH / VALIDATION ----------
  const [batchId, setBatchId] = useState("");
  const [validationResult, setValidationResult] = useState(null);
  const [validationLoading, setValidationLoading] = useState(false);
  const [validationError, setValidationError] = useState("");

  // ---------- BATCH VIEWER ----------
  const [batchDetails, setBatchDetails] = useState(null);
  const [batchDocuments, setBatchDocuments] = useState([]);
  const [batchEvents, setBatchEvents] = useState([]);
  const [batchViewerLoading, setBatchViewerLoading] = useState(false);

  // ---------- CERTIFY ----------
  const [certifyLoading, setCertifyLoading] = useState(false);
  const [certifyResponse, setCertifyResponse] = useState(null);

  // ---------- READ ----------
  const [readId, setReadId] = useState("");
  const [readData, setReadData] = useState(null);

  // ---------- VERIFY ----------
  const [verifyId, setVerifyId] = useState("");
  const [verifyData, setVerifyData] = useState(null);
  const [verifyLoading, setVerifyLoading] = useState(false);

  // ---------- REVOKE ----------
  const [revokeId, setRevokeId] = useState("");
  const [revokeReason, setRevokeReason] = useState("");
  const [revokeLoading, setRevokeLoading] = useState(false);

  // ---------- HISTORY ----------
  const [history, setHistory] = useState([]);
  const [filterId, setFilterId] = useState("");
  const [filterProducer, setFilterProducer] = useState("");

  const filteredHistory = useMemo(() => {
    return history.filter((item) => {
      const matchesId =
        !filterId || item.id.toLowerCase().includes(filterId.toLowerCase());
      const matchesProducer =
        !filterProducer ||
        item.producer.toLowerCase().includes(filterProducer.toLowerCase());
      return matchesId && matchesProducer;
    });
  }, [history, filterId, filterProducer]);

  const isBatchEligible =
    validationResult?.computed_evaluation?.eligible === true;

  const canCertify =
    isLoggedIn &&
    (authRole === "ADMIN" || authRole === "PRODUCER") &&
    isBatchEligible &&
    !!uploadResponse?.ipfs_hash;

  const canRevoke = isLoggedIn && (authRole === "ADMIN" || authRole === "AUDITOR");

  // =====================
  // Auth
  // =====================
  async function handleLogin(e) {
    e.preventDefault();

    const rolePayload = loginRole.trim();
    const t = toast.loading("Logging in...");
    try {
      const res = await fetch(`${API_BASE}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          role: rolePayload,
          email: loginEmail,
          password: loginPassword,
        }),
      });

      const data = await safeReadJson(res);
      toast.dismiss(t);

      if (!res.ok || !data?.success) {
        toast.error(getErrorMessage(res, data) || "Login failed");
        return;
      }

      const role = normalizeRole(data.role);
      setIsLoggedIn(true);
      setAuthRole(role);
      setAuthToken(data.token || "");
      toast.success(`Logged in as ${role || data.role}`);
      setCurrentTab("dashboard");
    } catch (err) {
      console.error(err);
      toast.dismiss(t);
      toast.error("Login failed (backend not reachable?)");
    }
  }

  function handleLogout() {
    setIsLoggedIn(false);
    setAuthRole("");
    setAuthToken("");
    setLoginEmail("");
    setLoginPassword("");
    toast("Logged out.");
  }

  // =====================
  // Upload
  // =====================
  async function handleUpload() {
    if (!file) return toast.error("Please choose a file!");

    const formData = new FormData();
    formData.append("file", file);

    const t = toast.loading("Uploading to IPFS...");
    try {
      const res = await fetch(`${API_BASE}/upload_to_ipfs/`, {
        method: "POST",
        body: formData,
      });

      const data = await safeReadJson(res);
      toast.dismiss(t);

      if (!res.ok) {
        toast.error(getErrorMessage(res, data));
        return;
      }

      setUploadResponse(data);
      toast.success("Uploaded to IPFS successfully!");
    } catch (err) {
      console.error(err);
      toast.dismiss(t);
      toast.error("Upload failed (backend not reachable?)");
    }
  }

  // =====================
  // Batch Viewer
  // =====================
  async function handleLoadBatchViewer() {
    if (!batchId.trim()) return toast.error("Enter a batch ID");

    setBatchViewerLoading(true);
    const t = toast.loading("Loading batch...");

    try {
      const [batchRes, docsRes, eventsRes] = await Promise.all([
        fetch(`${API_BASE}/batches/${batchId}`),
        fetch(`${API_BASE}/batches/${batchId}/documents`),
        fetch(`${API_BASE}/batches/${batchId}/events`),
      ]);

      const batchData = await safeReadJson(batchRes);
      const docsData = await safeReadJson(docsRes);
      const eventsData = await safeReadJson(eventsRes);

      toast.dismiss(t);
      setBatchViewerLoading(false);

      if (!batchRes.ok) {
        toast.error(getErrorMessage(batchRes, batchData));
        return;
      }

      setBatchDetails(batchData);
      setBatchDocuments(Array.isArray(docsData) ? docsData : []);
      setBatchEvents(Array.isArray(eventsData?.events) ? eventsData.events : []);

      toast.success("Batch loaded");
    } catch (err) {
      console.error(err);
      toast.dismiss(t);
      setBatchViewerLoading(false);
      toast.error("Failed to load batch");
    }
  }

  // =====================
  // Validate Batch
  // =====================
  async function handleValidateBatch() {
    if (!batchId.trim()) return toast.error("Enter a batch ID");

    setValidationLoading(true);
    setValidationError("");
    setValidationResult(null);

    const t = toast.loading("Validating batch...");

    try {
      const res = await fetch(`${API_BASE}/batches/${batchId}/evaluation`);
      const data = await safeReadJson(res);

      toast.dismiss(t);
      setValidationLoading(false);

      if (!res.ok) {
        setValidationError(getErrorMessage(res, data));
        toast.error("Validation failed");
        return;
      }

      setValidationResult(data);
      toast.success("Validation complete!");
    } catch (err) {
      console.error(err);
      toast.dismiss(t);
      setValidationLoading(false);
      toast.error("Validation error");
    }
  }

  // =====================
  // Read
  // =====================
  async function fetchPrettyCertificate(id) {
    const t = toast.loading("Fetching certificate...");
    try {
      const res = await fetch(
        `${API_BASE}/get_certificate_pretty/?certificateId=${encodeURIComponent(id)}`
      );
      const data = await safeReadJson(res);
      toast.dismiss(t);

      if (!res.ok) {
        toast.error(getErrorMessage(res, data));
        return null;
      }
      if (!data?.success || !data?.certificate) {
        toast.error(data?.error || "Certificate not found.");
        return null;
      }

      toast.success("Certificate fetched!");
      return data;
    } catch (err) {
      console.error(err);
      toast.dismiss(t);
      toast.error(`Read failed: ${err?.message || "unknown error"}`);
      return null;
    }
  }

  async function handleReadCertificate() {
    if (!readId) return toast.error("Enter a certificate ID");
    const data = await fetchPrettyCertificate(readId);
    if (data) setReadData(data);
  }

  // =====================
  // Verify
  // =====================
  async function handleVerifyCertificate() {
    if (!verifyId) return toast.error("Enter a certificate ID");
    setVerifyLoading(true);
    try {
      const data = await fetchPrettyCertificate(verifyId);
      if (data) setVerifyData(data);
    } finally {
      setVerifyLoading(false);
    }
  }

  // =====================
  // Certify Batch
  // =====================
  async function handleCertifyBatch() {
    if (!isLoggedIn || !(authRole === "ADMIN" || authRole === "PRODUCER")) {
      return toast.error("Login as Admin or Producer to certify.");
    }

    if (!batchId.trim()) {
      return toast.error("Enter a batch ID.");
    }

    if (!isBatchEligible) {
      return toast.error("Validate an eligible batch before certifying.");
    }

    if (!uploadResponse?.ipfs_hash) {
      return toast.error("Upload a supporting file to IPFS first.");
    }

    setCertifyLoading(true);
    const t = toast.loading("Certifying batch...");

    try {
      const res = await fetch(
        `${API_BASE}/batches/${batchId}/certify?wait_for_receipt=true&receipt_timeout=180`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${authToken}`,
          },
          body: JSON.stringify({
            ipfsHash: uploadResponse.ipfs_hash,
          }),
        }
      );

      const data = await safeReadJson(res);
      toast.dismiss(t);
      setCertifyLoading(false);

      if (!res.ok || data?.success === false) {
        toast.error(getErrorMessage(res, data));
        return;
      }

      setCertifyResponse(data);
      toast.success("Batch certified successfully!");

      const cert = data?.certificate;
      if (cert?.certificateId) {
        setReadId(cert.certificateId);
      }

      setHistory((prev) => [
        ...prev,
        {
          id: cert?.certificateId || `CERT-${batchId}`,
          producer: cert?.producer || cert?.producerId || "N/A",
          cid: cert?.ipfsHash || uploadResponse.ipfs_hash,
          carbonIntensity: cert?.carbonIntensity ?? "N/A",
          timestamp: Date.now(),
          status: 0,
          batchId,
        },
      ]);
    } catch (err) {
      console.error(err);
      toast.dismiss(t);
      setCertifyLoading(false);
      toast.error("Batch certification failed");
    }
  }

  // =====================
  // Revoke
  // =====================
  async function handleRevokeCertificate() {
    if (!canRevoke) {
      return toast.error("Login as Admin or Auditor to revoke certificates.");
    }
    if (!revokeId) return toast.error("Enter a certificate ID to revoke.");
    if (!revokeReason.trim()) return toast.error("Provide a revoke reason.");

    setRevokeLoading(true);
    const t = toast.loading("Revoking certificate...");

    try {
      const res = await fetch(
        `${API_BASE}/revoke_certificate/?wait_for_receipt=true&receipt_timeout=180`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${authToken}`,
          },
          body: JSON.stringify({
            certificateId: revokeId,
            reason: revokeReason.trim(),
          }),
        }
      );

      const data = await safeReadJson(res);
      toast.dismiss(t);
      setRevokeLoading(false);

      if (!res.ok || data?.error || data?.detail) {
        toast.error(getErrorMessage(res, data));
        return;
      }

      toast.success("Certificate revoked!");

      setHistory((prev) =>
        prev.map((h) =>
          h.id === revokeId ? { ...h, status: 1, revokeReason: revokeReason.trim() } : h
        )
      );

      if (readId && readId === revokeId) {
        setTimeout(async () => {
          const refreshed = await fetchPrettyCertificate(revokeId);
          if (refreshed) setReadData(refreshed);
        }, 2000);
      }
    } catch (err) {
      console.error(err);
      toast.dismiss(t);
      setRevokeLoading(false);
      toast.error("Revoke failed (backend not reachable?)");
    }
  }

  // =====================
  // Derived
  // =====================
  const parsedReadCert = readData?.certificate || null;
  const readQrPayload = readData?.qr_payload || null;

  const parsedVerifyCert = verifyData?.certificate || null;
  const verifyQrPayload = verifyData?.qr_payload || null;

  const currentBatch = batchDetails?.batch || null;

  // =====================
  // UI
  // =====================
  return (
    <div className="app-container">
      <header className="header">
        <h1>Green Hydrogen Certification Portal</h1>
        <p>Blockchain-based Traceability & Verification (Sepolia Testnet)</p>

        <div className="header-right">
          {isLoggedIn ? (
            <div className="user-info">
              <span className="role-pill">{authRole}</span>
              <button className="btn-secondary" onClick={handleLogout}>
                Logout
              </button>
            </div>
          ) : (
            <span className="role-pill role-guest">Guest</span>
          )}
        </div>
      </header>

      <nav className="nav-tabs">
        <button
          className={currentTab === "dashboard" ? "tab active" : "tab"}
          onClick={() => setCurrentTab("dashboard")}
        >
          Dashboard
        </button>
        <button
          className={currentTab === "verify" ? "tab active" : "tab"}
          onClick={() => setCurrentTab("verify")}
        >
          Verify Certificate
        </button>
        <button
          className={currentTab === "admin" ? "tab active" : "tab"}
          onClick={() => setCurrentTab("admin")}
        >
          Login / Roles
        </button>
      </nav>

      {currentTab === "admin" && (
        <section className="card single-card">
          <h2>Login</h2>
          <p className="helper-text">
            Uses backend endpoint <code>/auth/login</code>. Tokens are required for certify/revoke.
          </p>

          <form className="login-form" onSubmit={handleLogin}>
            <label>
              Role
              <select value={loginRole} onChange={(e) => setLoginRole(e.target.value)}>
                <option>Admin</option>
                <option>Producer</option>
                <option>Auditor</option>
              </select>
            </label>

            <label>
              Email
              <input
                type="email"
                value={loginEmail}
                onChange={(e) => setLoginEmail(e.target.value)}
                placeholder="admin@example.com"
              />
            </label>

            <label>
              Password
              <input
                type="password"
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                placeholder="••••••••"
              />
            </label>

            <button type="submit" className="btn-primary">
              Login
            </button>
          </form>

          {isLoggedIn && (
            <div className="result-box">
              <p>
                Logged in as <strong>{authRole}</strong>
              </p>
              <small>
                Token is stored in-memory in the browser (refresh will clear it).
              </small>
            </div>
          )}
        </section>
      )}

      {currentTab === "dashboard" && (
        <>
          <div className="card-container">
            <div className="card">
              <h2>1. Upload Document to IPFS</h2>
              <p className="helper-text">
                Upload a document (proof of origin, audit report, evidence file) to local IPFS.
              </p>

              <input type="file" onChange={(e) => setFile(e.target.files?.[0] || null)} />

              <button className="btn-primary" onClick={handleUpload}>
                Upload
              </button>

              {uploadResponse?.ipfs_hash && (
                <div className="result-box">
                  <p>
                    <strong>IPFS CID:</strong> {uploadResponse.ipfs_hash}
                  </p>

                  <a
                    href={`${IPFS_GATEWAY}/${uploadResponse.ipfs_hash}`}
                    target="_blank"
                    rel="noreferrer"
                    className="link"
                  >
                    Open via local IPFS gateway
                  </a>

                  <div className="qr-wrapper">
                    <QRCodeCanvas
                      value={`${IPFS_GATEWAY}/${uploadResponse.ipfs_hash}`}
                      size={120}
                    />
                    <small>QR: IPFS document link</small>
                  </div>
                </div>
              )}
            </div>

            <div className="card">
              <h2>2. Batch Viewer</h2>
              <p className="helper-text">
                Load a batch, inspect its details, linked documents, and traceability events.
              </p>

              <input
                type="text"
                placeholder="Batch ID (e.g. RFNBO-H2-0001)"
                value={batchId}
                onChange={(e) => setBatchId(e.target.value)}
              />

              <button
                className="btn-secondary"
                onClick={handleLoadBatchViewer}
                disabled={batchViewerLoading}
              >
                {batchViewerLoading ? "Loading..." : "Load Batch"}
              </button>

              {currentBatch && (
                <div className="result-box">
                  <p><strong>Batch ID:</strong> {currentBatch.batch_id}</p>
                  <p><strong>Producer ID:</strong> {currentBatch.producer_id}</p>
                  <p><strong>Energy Source:</strong> {currentBatch.energy_source}</p>
                  <p><strong>GHG Savings %:</strong> {currentBatch.ghg_savings_percent}</p>
                  <p><strong>Decision:</strong> {currentBatch.decision}</p>
                  {currentBatch.guarantee_of_origin_id && (
                    <p><strong>GO ID:</strong> {currentBatch.guarantee_of_origin_id}</p>
                  )}
                </div>
              )}
            </div>

            <div className="card">
              <h2>3. Validate Batch</h2>
              <p className="helper-text">
                Validate a hydrogen batch against compliance criteria before certification.
              </p>

              <button
                className="btn-primary"
                onClick={handleValidateBatch}
                disabled={validationLoading}
              >
                {validationLoading ? "Validating..." : "Validate Batch"}
              </button>

              {validationError && (
                <p className="warning-text">{validationError}</p>
              )}

              {validationResult?.computed_evaluation && (
                <div className="result-box">
                  <p>
                    <strong>Status:</strong>{" "}
                    <span
                      className={
                        isBatchEligible
                          ? "status-badge status-active"
                          : "status-badge status-revoked"
                      }
                    >
                      {isBatchEligible ? "Eligible" : "Not Eligible"}
                    </span>
                  </p>

                  {!isBatchEligible && (
                    <>
                      <p><strong>Failed checks:</strong></p>
                      <ul>
                        {validationResult.computed_evaluation.failures.map((f, i) => (
                          <li key={i}>{f}</li>
                        ))}
                      </ul>
                    </>
                  )}

                  {isBatchEligible && (
                    <p className="helper-text">
                      This batch passed all validation checks and can proceed to certification.
                    </p>
                  )}
                </div>
              )}
            </div>

            <div className="card">
              <h2>4. Certify Batch</h2>

              {!isLoggedIn || !(authRole === "ADMIN" || authRole === "PRODUCER") ? (
                <p className="warning-text">
                  Login as <strong>Admin</strong> or <strong>Producer</strong> to certify.
                </p>
              ) : null}

              {!uploadResponse?.ipfs_hash && (
                <p className="warning-text">
                  Upload a supporting document to IPFS first.
                </p>
              )}

              {!isBatchEligible && (
                <p className="warning-text">
                  Validate an eligible batch before certifying.
                </p>
              )}

              <button
                className="btn-primary"
                onClick={handleCertifyBatch}
                disabled={certifyLoading || !canCertify}
              >
                {certifyLoading ? "Certifying..." : "Certify Batch"}
              </button>

              {uploadResponse?.ipfs_hash && (
                <small className="helper-text">
                  Using IPFS CID: <code>{uploadResponse.ipfs_hash}</code>
                </small>
              )}

              {certifyResponse?.certificate && (
                <div className="result-box">
                  <p><strong>Certificate ID:</strong> {certifyResponse.certificate.certificateId}</p>
                  <p><strong>Producer:</strong> {certifyResponse.certificate.producer}</p>
                  <p><strong>Carbon Intensity:</strong> {certifyResponse.certificate.carbonIntensity}</p>
                  <p><strong>Tx Hash:</strong> {certifyResponse.transaction_hash}</p>
                </div>
              )}
            </div>

            <div className="card">
              <h2>5. Read Certificate</h2>

              <input
                type="text"
                placeholder="Certificate ID to read"
                value={readId}
                onChange={(e) => setReadId(e.target.value)}
              />

              <button className="btn-secondary" onClick={handleReadCertificate}>
                Read Certificate
              </button>

              {parsedReadCert && (
                <div className="result-box">
                  <div className="cert-header">
                    <h3>{parsedReadCert.certificateId}</h3>
                    <span className={statusColor(parsedReadCert.status)}>
                      {parsedReadCert.statusText || mapStatus(parsedReadCert.status)}
                    </span>
                  </div>

                  <p><strong>Producer:</strong> {parsedReadCert.producer}</p>
                  <p><strong>Certifier:</strong> {parsedReadCert.certifier}</p>
                  <p><strong>Carbon Intensity:</strong> {parsedReadCert.carbonIntensity}</p>
                  <p><strong>IPFS Hash:</strong> {parsedReadCert.ipfsHash}</p>

                  <p>
                    <strong>Issued At:</strong>{" "}
                    {parsedReadCert.issuedAtIso
                      ? new Date(parsedReadCert.issuedAtIso).toLocaleString()
                      : new Date(parsedReadCert.issuedAt * 1000).toLocaleString()}
                  </p>

                  <p>
                    <strong>IPFS URL:</strong>{" "}
                    <a
                      className="link"
                      target="_blank"
                      rel="noreferrer"
                      href={parsedReadCert.ipfsUrl || `${IPFS_GATEWAY}/${parsedReadCert.ipfsHash}`}
                    >
                      Open document
                    </a>
                  </p>

                  {parsedReadCert.revokeReason && (
                    <p className="warning-text">
                      <strong>Revoke Reason:</strong> {parsedReadCert.revokeReason}
                    </p>
                  )}

                  <div className="qr-wrapper">
                    <QRCodeCanvas
                      value={readQrPayload ? JSON.stringify(readQrPayload) : JSON.stringify(parsedReadCert)}
                      size={130}
                    />
                    <small>QR: Certificate payload (backend-powered)</small>
                  </div>

                  <details>
                    <summary>Raw API JSON</summary>
                    <pre>{JSON.stringify(readData, null, 2)}</pre>
                  </details>
                </div>
              )}
            </div>

            <div className="card">
              <h2>6. Revoke Certificate</h2>

              {!canRevoke && (
                <p className="warning-text">
                  Login as <strong>Admin</strong> or <strong>Auditor</strong> to revoke.
                </p>
              )}

              <input
                type="text"
                placeholder="Certificate ID to revoke"
                value={revokeId}
                onChange={(e) => setRevokeId(e.target.value)}
              />

              <input
                type="text"
                placeholder="Revoke reason"
                value={revokeReason}
                onChange={(e) => setRevokeReason(e.target.value)}
              />

              <button
                className="btn-primary"
                onClick={handleRevokeCertificate}
                disabled={revokeLoading || !canRevoke}
              >
                {revokeLoading ? "Revoking..." : "Revoke"}
              </button>

              
            </div>
          </div>

          {(batchDocuments.length > 0 || batchEvents.length > 0) && (
            <div className="history-section">
              <h2>Batch Traceability Viewer</h2>

              {batchDocuments.length > 0 && (
                <>
                  <h3>Linked Documents</h3>
                  <table>
                    <thead>
                      <tr>
                        <th>Document ID</th>
                        <th>Type</th>
                        <th>Issuer</th>
                        <th>Signature</th>
                        <th>IPFS</th>
                      </tr>
                    </thead>
                    <tbody>
                      {batchDocuments.map((doc, index) => (
                        <tr key={index}>
                          <td>{doc.document_id}</td>
                          <td>{doc.document_type}</td>
                          <td>{doc.issuer_id}</td>
                          <td>{String(doc.digital_signature_valid)}</td>
                          <td>
                            {doc.ipfs_cid ? (
                              <a
                                href={`${IPFS_GATEWAY}/${doc.ipfs_cid}`}
                                target="_blank"
                                rel="noreferrer"
                                className="link"
                              >
                                {doc.ipfs_cid.slice(0, 14)}...
                              </a>
                            ) : (
                              "N/A"
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}

              {batchEvents.length > 0 && (
                <>
                  <h3 style={{ marginTop: "1.5rem" }}>Batch Events</h3>
                  <table>
                    <thead>
                      <tr>
                        <th>Event</th>
                        <th>From</th>
                        <th>To</th>
                        <th>Timestamp</th>
                      </tr>
                    </thead>
                    <tbody>
                      {batchEvents.map((evt, index) => (
                        <tr key={index}>
                          <td>{evt.event_type}</td>
                          <td>{evt.from_actor}</td>
                          <td>{evt.to_actor}</td>
                          <td>{evt.event_timestamp}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
            </div>
          )}

          <div className="history-section">
            <h2>Issued Certificate History (local session)</h2>

            <div className="filters-row">
              <input
                type="text"
                placeholder="Filter by ID"
                value={filterId}
                onChange={(e) => setFilterId(e.target.value)}
              />
              <input
                type="text"
                placeholder="Filter by Producer"
                value={filterProducer}
                onChange={(e) => setFilterProducer(e.target.value)}
              />
            </div>

            {filteredHistory.length === 0 ? (
              <p className="helper-text">No certificates in history yet. Certify one to see it here.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Producer</th>
                    <th>CID</th>
                    <th>Carbon</th>
                    <th>Status</th>
                    <th>Timestamp</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredHistory.map((h, index) => (
                    <tr key={index}>
                      <td>{h.id}</td>
                      <td>{h.producer}</td>
                      <td className="cid-cell">
                        <a
                          href={`${IPFS_GATEWAY}/${h.cid}`}
                          target="_blank"
                          rel="noreferrer"
                          className="link"
                        >
                          {h.cid?.slice(0, 10)}...
                        </a>
                      </td>
                      <td>{h.carbonIntensity}</td>
                      <td>
                        <span className={statusColor(h.status)}>
                          {mapStatus(h.status)}
                        </span>
                      </td>
                      <td>{new Date(h.timestamp).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}

      {currentTab === "verify" && (
        <section className="card single-card">
          <h2>Public Certificate Verification</h2>
          <p className="helper-text">Anyone can verify a certificate using only the Certificate ID.</p>

          <div className="verify-form">
            <input
              type="text"
              placeholder="Enter Certificate ID"
              value={verifyId}
              onChange={(e) => setVerifyId(e.target.value)}
            />

            <button className="btn-primary" onClick={handleVerifyCertificate} disabled={verifyLoading}>
              {verifyLoading ? "Verifying..." : "Verify"}
            </button>
          </div>

          {parsedVerifyCert && (
            <div className="result-box verify-result">
              <div className="cert-header">
                <h3>{parsedVerifyCert.certificateId}</h3>
                <span className={statusColor(parsedVerifyCert.status)}>
                  {parsedVerifyCert.statusText || mapStatus(parsedVerifyCert.status)}
                </span>
              </div>

              <p><strong>Producer:</strong> {parsedVerifyCert.producer}</p>
              <p><strong>Carbon Intensity:</strong> {parsedVerifyCert.carbonIntensity}</p>

              <p>
                <strong>IPFS Document:</strong>{" "}
                <a
                  href={parsedVerifyCert.ipfsUrl || `${IPFS_GATEWAY}/${parsedVerifyCert.ipfsHash}`}
                  target="_blank"
                  rel="noreferrer"
                  className="link"
                >
                  View on IPFS (local)
                </a>
              </p>

              <p>
                <strong>Issued At:</strong>{" "}
                {parsedVerifyCert.issuedAtIso
                  ? new Date(parsedVerifyCert.issuedAtIso).toLocaleString()
                  : new Date(parsedVerifyCert.issuedAt * 1000).toLocaleString()}
              </p>

              {parsedVerifyCert.status === 1 && parsedVerifyCert.revokeReason && (
                <p className="warning-text">
                  <strong>Revoke reason:</strong> {parsedVerifyCert.revokeReason}
                </p>
              )}

              <div className="qr-wrapper">
                <QRCodeCanvas
                  value={
                    verifyQrPayload
                      ? JSON.stringify(verifyQrPayload)
                      : JSON.stringify({
                          certificateId: parsedVerifyCert.certificateId,
                          status: parsedVerifyCert.statusText || mapStatus(parsedVerifyCert.status),
                          ipfsHash: parsedVerifyCert.ipfsHash,
                          producer: parsedVerifyCert.producer,
                        })
                  }
                  size={130}
                />
                <small>QR: Verification payload (backend-powered)</small>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
