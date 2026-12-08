def test_forward_auth_migration(authentik_stack, authentik_command, authentication_check):
    authentication_check("domain_cookie_baseline")
    authentication_check("callback_routes")

    copy = authentik_stack["worker"].exec_run([
        "bash", "/tmp/copy-blueprints.sh", "--apply", "--destination", "/blueprints/homelab",
    ])
    assert copy.exit_code == 0, copy.output.decode(errors="replace")
    authentik_command("verify_blueprint_and_reapplication")

    authentik_command("switch_to_single_app_providers")
    authentik_stack["outpost"].restart(timeout=5)

    authentication_check("dashboard_access")
    authentication_check("callback_routes")
    authentication_check("human_login_and_sso")
