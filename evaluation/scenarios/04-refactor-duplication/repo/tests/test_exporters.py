from reports.exporters import export_users


def test_users_header():
    assert export_users([]) == "id,name,email\r\n"
