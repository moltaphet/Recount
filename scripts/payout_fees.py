"""Fees for writes that send GEN (withdraw_unjudged, claim, close_round).

`Account.emit_transfer` is an external message, paid from the transaction's message budget.
Without an allocation for the recipient the VM stops with `fee below_minimum`.
"""
from genlayer_py.transactions.fees import encode_external_message_fee_params

FEE_KEYS = ("distribution", "messageAllocations", "feeValue")
TRANSFER_GAS = 100_000          # a plain value send, with room; the unused part is refunded


def transfer_options(client, recipient: str) -> dict:
    policy = client.estimate_transaction_fees()["policy"]
    price = int(policy["receiptGasPrice"]) * 12 // 10      # 20% headroom over the live price
    budget = TRANSFER_GAS * price
    return {"totalMessageFees": budget, "messageAllocations": [{
        "messageType": "external", "onAcceptance": False, "recipient": recipient, "budget": budget,
        "feeParams": encode_external_message_fee_params({"gasLimit": TRANSFER_GAS, "maxGasPrice": price})}]}


def transfer_fees(client, recipient: str) -> dict:
    e = client.estimate_transaction_fees(transfer_options(client, recipient))
    return {k: e[k] for k in FEE_KEYS if k in e}
