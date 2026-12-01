"""Duration limit shared by server-side flight entry points."""
from decimal import Decimal

MAX_FLIGHT_DURATION = Decimal('60.0')
DURATION_LIMIT_MESSAGE = 'Duration Cannot Exceed 60.0 Hours.'
MIN_FLIGHT_DURATION = Decimal('0.1')
DURATION_MIN_MESSAGE = 'Duration Must Be Greater Than Zero.'
DURATION_REVIEW_MESSAGE = 'Duration Exceeds 30 Hours. Please Verify.'
