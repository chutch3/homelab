def test_native_blueprint_and_reapplication(authentik_lab):
    assert authentik_lab.results["blueprint"] == {
        "automatic_application": True,
        "credential_preservation": True,
        "membership_preservation": True,
        "outpost_unchanged": True,
        "policy_checks": 110,
        "empty_group_checks": 70,
        "native_policy_checks": 70,
        "native_settings_preserved": True,
        "legacy_exclusions_preserved": True,
        "missing_native_app_rejected": True,
    }
    assert authentik_lab.results["cutover"]["single_app_providers"] == 22


def test_production_callback_rules(authentik_lab):
    assert authentik_lab.results["callbacks"] == {
        "registered_hosts": 23,
        "unregistered_hosts_rejected": True,
        "application_path_protected": True,
    }


def test_dashboard_client_authentication(authentik_lab):
    result = authentik_lab.client("http")
    assert result["display_login"] and result["bearer_reuse"]
    assert result["per_request_authentication"]
    assert result["other_app_denied"] in (302, 401, 403)


def test_human_login_callbacks_and_sso(authentik_lab):
    result = authentik_lab.client("browser")
    assert result["human_login"] and result["cross_app_sso"]
    assert result["callback_errors"] == 0
    assert result["cookie_attributes"]
