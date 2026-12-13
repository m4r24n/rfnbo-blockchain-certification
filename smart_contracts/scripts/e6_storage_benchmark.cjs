const hre = require("hardhat");
const fs = require("fs");
const path = require("path");

async function main() {

    const provider = hre.network.provider;

    const rpc = (method, params = []) =>
        provider.send(method, params);

    const chainId = Number(await rpc("eth_chainId"));

    if (chainId !== 31337) {
        throw new Error("STOP: Expected local Hardhat network");
    }

    const accounts = await rpc("eth_accounts");
    const sender = accounts[0];

    const artifact = await hre.artifacts.readArtifact(
        "E6StorageBenchmark"
    );

    const out = "e6_results";

    fs.mkdirSync(out, { recursive: true });

    const csvPath = path.join(
        out, "e6_local_storage_gas.csv"
    );

    if (fs.existsSync(csvPath)) {
        throw new Error(
            "STOP: Existing measurements found. Do not overwrite."
        );
    }

    const hex = n => "0x" + BigInt(n).toString(16);

    const word = n =>
        BigInt(n).toString(16).padStart(64, "0");

    async function send(to, data) {

        const tx = {
            from: sender,
            data: data
        };

        if (to) {
            tx.to = to;
        }

        const estimate = BigInt(
            await rpc("eth_estimateGas", [tx])
        );

        tx.gas = hex(estimate * 125n / 100n);

        const hash = await rpc(
            "eth_sendTransaction", [tx]
        );

        const receipt = await rpc(
            "eth_getTransactionReceipt", [hash]
        );

        if (!receipt || Number(receipt.status) !== 1) {
            throw new Error("Transaction failed: " + hash);
        }

        return receipt;
    }

    const deployment = await send(
        null, artifact.bytecode
    );

    const address = deployment.contractAddress;

    const block = await rpc(
        "eth_getBlockByNumber", ["latest", false]
    );

    console.log("Network:", hre.network.name);
    console.log("Chain ID:", chainId);
    console.log("Contract:", address);
    console.log("Block gas limit:", Number(block.gasLimit));

    const sizes = [1024, 4096, 16384];

    const methods = [
        ["contract_storage", "storeEvidence"],
        ["calldata_only", "calldataOnly"],
        ["event", "logEvidence"]
    ];

    const selectors = {};

    for (const [label, method] of methods) {

        const signature = method + "(bytes)";

        const encoded = "0x" +
            Buffer.from(signature).toString("hex");

        const hash = await rpc("web3_sha3", [encoded]);

        selectors[method] = hash.slice(2, 10);
    }

    const rows = [];

    fs.writeFileSync(
        csvPath,
        "size_kib,size_bytes,method,gas_used," +
        "receipt_status,tx_hash,block_number\n"
    );

    for (const size of sizes) {

        const payload = "ab".repeat(size);

        for (const [label, method] of methods) {

            const data = "0x" +
                selectors[method] +
                word(32) +
                word(size) +
                payload;

            const receipt = await send(address, data);

            const row = {
                size_kib: size / 1024,
                size_bytes: size,
                method: label,
                gas_used: Number(receipt.gasUsed),
                receipt_status: Number(receipt.status),
                tx_hash: receipt.transactionHash,
                block_number: Number(receipt.blockNumber)
            };

            rows.push(row);

            fs.appendFileSync(
                csvPath,
                Object.values(row).join(",") + "\n"
            );

            console.log(
                `${size / 1024} KiB | ${label} | ` +
                `gas=${row.gas_used} | ` +
                `status=${row.receipt_status}`
            );
        }
    }

    const storage = rows.filter(
        r => r.method === "contract_storage"
    );

    const lower = storage.find(
        r => r.size_bytes === 4096
    );

    const upper = storage.find(
        r => r.size_bytes === 16384
    );

    const gasPerByte =
        (upper.gas_used - lower.gas_used) /
        (upper.size_bytes - lower.size_bytes);

    const estimated100KiB = Math.ceil(
        upper.gas_used +
        gasPerByte * (102400 - 16384)
    );

    const metadata = {
        timestamp_utc: new Date().toISOString(),
        network: hre.network.name,
        chain_id: chainId,
        benchmark_contract: address,
        deployment_gas: Number(deployment.gasUsed),
        local_block_gas_limit: Number(block.gasLimit),
        payload_sizes_bytes: sizes,
        payload_definition: "Repeated non-zero byte 0xab",
        storage_condition: "Previously unused storage slots",
        measurement_interface: "Native Hardhat JSON-RPC",
        measurements: rows.length,
        marginal_storage_gas_per_byte: gasPerByte,
        estimated_100_kib_storage_gas: estimated100KiB,
        estimate_method: "Linear extrapolation from 4 and 16 KiB"
    };

    fs.writeFileSync(
        path.join(out, "e6_local_metadata.json"),
        JSON.stringify(metadata, null, 2)
    );

    console.log("\n=== E6 LOCAL RESULTS ===");
    console.log("Measurements:", rows.length);
    console.log(
        "Successful:",
        rows.filter(r => r.receipt_status === 1).length
    );
    console.log("Estimated 100 KiB gas:", estimated100KiB);
    console.log("Local block gas limit:", Number(block.gasLimit));
    console.log("Results directory:", path.resolve(out));
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
