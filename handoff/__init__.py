from service_support import Problem

# The whole service uses one published cancellation cutoff policy.
# "offer"    -> cancellation closes when A signs the handoff out.
# "pickup"   -> cancellation stays open until B picks the handoff up.
DEFAULT_CUTOFF = 'pickup'
CUTOFFS = ('offer', 'pickup')


def current_cutoff():
    import os
    value = os.environ.get('FESTIVAL_HANDOFF_CUTOFF', DEFAULT_CUTOFF)
    if value not in CUTOFFS:
        raise Problem(503, 'invalid_cutoff_configuration')
    return value
