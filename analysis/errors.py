"""Targeted exceptions raised by the pipeline.

The Flask layer catches PipelineError and shows the message to the user, so each
message is written to be readable by a non-programmer.
"""


class PipelineError(Exception):
    """Base class for expected, user-reportable pipeline problems."""


class DatasetNotFoundError(PipelineError):
    """The dataset file is not in data/raw."""


class DatasetFormatError(PipelineError):
    """The file cannot be read as CSV or has too few columns."""


class MissingColumnError(PipelineError):
    """A required column (timestamp or frequency) could not be found."""


class ConversionError(PipelineError):
    """Too many values could not be converted to numbers or dates."""


class EmptySubsetError(PipelineError):
    """The approved filter retained no observations."""


class InsufficientDataError(PipelineError):
    """There are not enough valid observations for a reliable statistic."""
