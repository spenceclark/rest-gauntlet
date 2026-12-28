"""Runs in InvenTree's Django shell. Creates the API user and prints its token once."""

import datetime

from django.contrib.auth.models import Group, User
from users.models import ApiToken, UserProfile

user = User.objects.create_user("gauntlet_reader")  # no password, so token access only
UserProfile.objects.get_or_create(user=user)  # normally made by a signal that the shell skips
user.groups.set([Group.objects.get(name="readers")])
token = ApiToken.objects.create(user=user, name="gauntlet", expiry=datetime.date(2099, 12, 31))
print("TOKEN=" + token._raw_secret)
