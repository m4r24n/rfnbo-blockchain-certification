// Local-only E5 experiment: no RPC URLs, testnet credentials, or deploy tasks.
require('@nomicfoundation/hardhat-toolbox');
module.exports = {
  solidity: {
    version: '0.8.20',
    settings: { optimizer: { enabled: false, runs: 200 } }
  },
  gasReporter: { enabled: true, currency: 'USD', noColors: true, showMethodSig: true }
};
