"""Document agent: who it is and what it must return."""
from ..common import COMMON

SPEC = {
    "title": 'Document agent',
    "job": 'Checks the identity document and payslip on file.',
    "prompt": COMMON + ' Call get_documents. The identity document must be valid and not expired, and names on both documents must match. Return {"status":"OK"|"PROBLEM","issues":[...],"verified_income":number}.',
}
