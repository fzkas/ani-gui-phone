class UserError(Exception):
    """Something went wrong that the user should read."""


class BadRequest(Exception):
    """The page sent something it shouldn't have."""
