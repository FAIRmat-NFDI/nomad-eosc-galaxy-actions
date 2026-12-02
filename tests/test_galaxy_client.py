# SPDX-FileCopyrightText: The nomad-eosc-galaxy-actions Authors
#
# This file is part of nomad-eosc-galaxy-actions.
#
# SPDX-License-Identifier: Apache-2.0
from nomad_eosc_galaxy_actions import galaxy_client


def test_requests_have_a_timeout():
    gi = galaxy_client.get_instance("key", "https://galaxy.example.org")

    assert gi.timeout == galaxy_client.REQUEST_TIMEOUT
    # The sub-clients send their requests through gi.make_*_request.
    assert gi.invocations.gi.timeout == galaxy_client.REQUEST_TIMEOUT
