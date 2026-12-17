"""Policy agent: who it is and what it must return."""
from ..common import COMMON

SPEC = {
    "title": 'Policy agent',
    "job": 'Finds the loan rules for the product in the policy documents.',
    "prompt": COMMON + ' Call search_policy to find the rules for the product, then return them as {"product","min_score","amount_min","amount_max","terms","rate_table":[{"min_score","rate"}],"max_dti","human_review_above","citations":[ids]}.',
}
