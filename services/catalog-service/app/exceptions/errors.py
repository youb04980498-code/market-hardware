"""GraphQL errors. Dependency failures are masked so clients never see infrastructure details."""
from graphql import GraphQLError


def bad_input(message):
    raise GraphQLError(message, extensions={'code': 'BAD_USER_INPUT'})


def unavailable():
    raise GraphQLError('Catalogue temporarily unavailable', extensions={'code': 'SERVICE_UNAVAILABLE'}) from None
