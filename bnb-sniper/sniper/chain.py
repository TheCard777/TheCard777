"""BNB Chain access: PancakeSwap V2 factory/router, quotes, buys and sells.

New pairs are found by watching the factory's pair counter (allPairsLength /
allPairs), which works on every public RPC node. Public BSC nodes refuse
eth_getLogs, so event-based discovery would not work for most users.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

PANCAKE_V2_FACTORY = "0xcA143Ce32Fe78f1f7019d7d551a6402fC5350c73"
PANCAKE_V2_ROUTER = "0x10ED43C718714eb63d5aA57B78B54704E256024E"
BSC_CHAIN_ID = 56

def _fn(name, inputs, outputs, mutability="view", payable=False):
    return {
        "name": name,
        "type": "function",
        "inputs": [{"name": f"a{i}", "type": t} for i, t in enumerate(inputs)],
        "outputs": [{"name": "", "type": t} for t in outputs],
        "stateMutability": "payable" if payable else mutability,
    }

FACTORY_ABI = [_fn("allPairsLength", [], ["uint256"]), _fn("allPairs", ["uint256"], ["address"])]
PAIR_ABI = [
    _fn("token0", [], ["address"]),
    _fn("token1", [], ["address"]),
    _fn("getReserves", [], ["uint112", "uint112", "uint32"]),
]
ERC20_ABI = [
    _fn("symbol", [], ["string"]),
    _fn("decimals", [], ["uint8"]),
    _fn("balanceOf", ["address"], ["uint256"]),
    _fn("allowance", ["address", "address"], ["uint256"]),
    _fn("approve", ["address", "uint256"], ["bool"], "nonpayable"),
]
ROUTER_ABI = [
    _fn("WETH", [], ["address"]),
    _fn("getAmountsOut", ["uint256", "address[]"], ["uint256[]"]),
    _fn(
        "swapExactETHForTokensSupportingFeeOnTransferTokens",
        ["uint256", "address[]", "address", "uint256"], [], payable=True,
    ),
    _fn(
        "swapExactTokensForETHSupportingFeeOnTransferTokens",
        ["uint256", "uint256", "address[]", "address", "uint256"], [], "nonpayable",
    ),
]

MAX_UINT256 = 2**256 - 1


@dataclass
class NewPair:
    index: int
    pair: str
    token: str          # the non-WBNB token
    token_is_0: bool
    found_at: float


@dataclass
class TxResult:
    ok: bool
    tx_hash: str
    detail: str = ""


class Chain:
    def __init__(self, rpc_url: str, private_key: str = "", timeout: float = 20):
        self.w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": timeout}))
        self.w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
        self.factory = self.w3.eth.contract(Web3.to_checksum_address(PANCAKE_V2_FACTORY), abi=FACTORY_ABI)
        self.router = self.w3.eth.contract(Web3.to_checksum_address(PANCAKE_V2_ROUTER), abi=ROUTER_ABI)
        self.account = self.w3.eth.account.from_key(private_key) if private_key else None
        self.wbnb = ""

    # --- connection ---------------------------------------------------------
    def connect(self) -> int:
        chain_id = self.w3.eth.chain_id
        if chain_id != BSC_CHAIN_ID:
            raise RuntimeError(f"Ce noeud RPC n'est pas sur BNB Chain (chain id {chain_id}, attendu 56).")
        # Read WBNB from the router instead of trusting a hard-coded address.
        self.wbnb = self.router.functions.WETH().call()
        return self.w3.eth.block_number

    @property
    def address(self) -> str:
        return self.account.address if self.account else ""

    def bnb_balance(self) -> float:
        return float(Web3.from_wei(self.w3.eth.get_balance(self.address), "ether")) if self.account else 0.0

    # --- discovery ----------------------------------------------------------
    def pair_count(self) -> int:
        return self.factory.functions.allPairsLength().call()

    def new_pair(self, index: int) -> NewPair | None:
        """The pair at this index if it trades against WBNB, else None."""
        address = self.factory.functions.allPairs(index).call()
        pair = self.w3.eth.contract(address, abi=PAIR_ABI)
        token0 = pair.functions.token0().call()
        token1 = pair.functions.token1().call()
        if token1 == self.wbnb:
            return NewPair(index, address, token0, True, time.time())
        if token0 == self.wbnb:
            return NewPair(index, address, token1, False, time.time())
        return None

    def bnb_liquidity(self, pair: NewPair) -> float:
        """BNB side of the pool, in BNB."""
        reserves = self.w3.eth.contract(pair.pair, abi=PAIR_ABI).functions.getReserves().call()
        wbnb_reserve = reserves[1] if pair.token_is_0 else reserves[0]
        return float(Web3.from_wei(wbnb_reserve, "ether"))

    def token_meta(self, token: str) -> tuple[str, int]:
        contract = self.w3.eth.contract(token, abi=ERC20_ABI)
        try:
            symbol = contract.functions.symbol().call()
        except Exception:
            symbol = token[:8]
        return symbol, contract.functions.decimals().call()

    def token_balance(self, token: str) -> int:
        return self.w3.eth.contract(token, abi=ERC20_ABI).functions.balanceOf(self.address).call()

    # --- quotes -------------------------------------------------------------
    def quote_buy(self, token: str, bnb_amount: float) -> int:
        amounts = self.router.functions.getAmountsOut(
            Web3.to_wei(bnb_amount, "ether"), [self.wbnb, token]
        ).call()
        return amounts[-1]

    def quote_sell(self, token: str, token_amount: int) -> float:
        """BNB received for token_amount (before the token's own sell tax)."""
        if token_amount <= 0:
            return 0.0
        amounts = self.router.functions.getAmountsOut(token_amount, [token, self.wbnb]).call()
        return float(Web3.from_wei(amounts[-1], "ether"))

    # --- transactions -------------------------------------------------------
    def _send(self, call, value: int = 0) -> TxResult:
        tx = call.build_transaction({
            "from": self.address,
            "value": value,
            "nonce": self.w3.eth.get_transaction_count(self.address, "pending"),
            "chainId": BSC_CHAIN_ID,
            "gasPrice": self.w3.eth.gas_price,
        })
        tx["gas"] = int(self.w3.eth.estimate_gas(tx) * 1.3)
        signed = self.account.sign_transaction(tx)
        tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
        receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=90)
        ok = receipt.status == 1
        return TxResult(ok, tx_hash.hex(), "" if ok else "transaction annulee par la blockchain (revert)")

    def buy(self, token: str, bnb_amount: float, slippage_percent: float, tax_percent: float = 0.0) -> TxResult:
        # getAmountsOut ignores the token's own tax: leave room for it, or the
        # swap reverts on every taxed token.
        expected = self.quote_buy(token, bnb_amount)
        min_out = int(expected * max(0.0, 1 - (slippage_percent + tax_percent) / 100))
        call = self.router.functions.swapExactETHForTokensSupportingFeeOnTransferTokens(
            min_out, [self.wbnb, token], self.address, int(time.time()) + 120
        )
        return self._send(call, value=Web3.to_wei(bnb_amount, "ether"))

    def ensure_approved(self, token: str, amount: int) -> TxResult | None:
        contract = self.w3.eth.contract(token, abi=ERC20_ABI)
        if contract.functions.allowance(self.address, self.router.address).call() >= amount:
            return None
        return self._send(contract.functions.approve(self.router.address, MAX_UINT256))

    def sell(self, token: str, token_amount: int, slippage_percent: float, tax_percent: float = 0.0) -> TxResult:
        # Reflection / rebasing tokens: never try to sell more than is held.
        token_amount = min(token_amount, self.token_balance(token))
        if token_amount <= 0:
            return TxResult(False, "", "plus aucun token dans le wallet")
        approval = self.ensure_approved(token, token_amount)
        if approval is not None and not approval.ok:
            return approval
        expected_wei = Web3.to_wei(self.quote_sell(token, token_amount), "ether")
        min_out = int(expected_wei * max(0.0, 1 - (slippage_percent + tax_percent) / 100))
        call = self.router.functions.swapExactTokensForETHSupportingFeeOnTransferTokens(
            token_amount, min_out, [token, self.wbnb], self.address, int(time.time()) + 120
        )
        return self._send(call)
