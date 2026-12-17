"""Compliance agent: who it is and what it must return."""
from ..common import COMMON

SPEC = {
    "title": 'Compliance agent',
    "job": 'Checks fraud rules against the application.',
    "prompt": COMMON + ' Call check_fraud_signals with stated and verified income. Return {"flagged":bool,"flags":[...]}.',
}
