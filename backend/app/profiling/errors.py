"""Input errors for the standalone profiler, without HTTP dependencies."""


class ProfileInputError(ValueError):
    """The input contains a structure that Phase 2 cannot safely profile."""
