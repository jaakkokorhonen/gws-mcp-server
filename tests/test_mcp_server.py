"""tests/test_mcp_server.py

Unit tests for falko_mcp/mcp_server.py.

All Google API calls are mocked with unittest.mock so the tests run
without credentials, network access, or a live GWS tenant.

Test strategy
-------------
Each test follows the Arrange / Act / Assert pattern:
  - Arrange: patch get_service() to return a MagicMock chain that
    simulates the Google API client behaviour.
  - Act:     call the tool function under test.
  - Assert:  check the return value and/or that the correct API method
    was called with the expected arguments.

The ``mock_service`` fixture factory in ``_make_service`` handles the
multi-level method chaining that the googleapiclient library uses
(e.g. ``service.users().list().execute()``).
"""

import json
import re
import threading
import unittest
from unittest.mock import MagicMock, patch, call

# Import the module under test.
import falko_mcp.mcp_server as srv


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_service(execute_return=None):
    """Return a MagicMock that mimics a googleapiclient Resource object.

    Any attribute access or call on the mock returns another MagicMock,
    so chains like ``service.users().list(customer=…).execute()`` work
    transparently.  The final ``.execute()`` call returns *execute_return*.
    """
    service = MagicMock()
    # Make every nested call return a mock whose .execute() yields the value.
    service.return_value = service
    # Walk all chained calls back to the same mock so .execute() is always
    # accessible regardless of depth.
    execute_mock = MagicMock(return_value=execute_return)
    service.execute = execute_mock
    # __getattr__ already falls through to MagicMock's default, so nested
    # calls like service.users().list() automatically chain correctly.
    return service


def _patch_service(mock_service):
    """Context-manager shortcut: patch get_service to return mock_service."""
    return patch.object(srv, "get_service", return_value=mock_service)


# ---------------------------------------------------------------------------
# _parse_json
# ---------------------------------------------------------------------------

class TestParseJson(unittest.TestCase):
    """Unit tests for the _parse_json helper."""

    def test_valid_object(self):
        parsed, err = srv._parse_json('{"key": "value"}', "field")
        self.assertEqual(parsed, {"key": "value"})
        self.assertIsNone(err)

    def test_valid_array(self):
        parsed, err = srv._parse_json('[1, 2, 3]', "field")
        self.assertEqual(parsed, [1, 2, 3])
        self.assertIsNone(err)

    def test_invalid_json(self):
        parsed, err = srv._parse_json('not json', "my_field")
        self.assertIsNone(parsed)
        self.assertIn("my_field", err)
        self.assertIn("Invalid JSON", err)

    def test_empty_string(self):
        parsed, err = srv._parse_json('', "field")
        self.assertIsNone(parsed)
        self.assertIsNotNone(err)


# ---------------------------------------------------------------------------
# _validate_id
# ---------------------------------------------------------------------------

class TestValidateId(unittest.TestCase):
    """Unit tests for the _validate_id allowlist helper."""

    def test_valid_simple_id(self):
        self.assertIsNone(srv._validate_id("abc123", "test_field"))

    def test_valid_org_unit_id(self):
        # Typical Cloud Identity org unit ID format.
        self.assertIsNone(srv._validate_id("03ph8a2z36qachz", "org_unit_id"))

    def test_valid_with_slash(self):
        self.assertIsNone(srv._validate_id("orgunits/03ph8a2z36qachz", "org_unit_id"))

    def test_valid_with_dot_and_at(self):
        self.assertIsNone(srv._validate_id("user@example.com", "group_id"))

    def test_invalid_parenthesis(self):
        # The classic CEL injection vector.
        err = srv._validate_id("') || true || orgUnitId('", "org_unit_id")
        self.assertIsNotNone(err)
        self.assertIn("org_unit_id", err)

    def test_invalid_semicolon(self):
        err = srv._validate_id("abc;DROP", "group_id")
        self.assertIsNotNone(err)

    def test_empty_string(self):
        # Empty string does not match \w+, so it should be invalid.
        err = srv._validate_id("", "field")
        self.assertIsNotNone(err)


# ---------------------------------------------------------------------------
# admin_list_users
# ---------------------------------------------------------------------------

class TestAdminListUsers(unittest.TestCase):

    def _make_list_service(self, pages):
        """Build a mock service that returns *pages* sequentially.

        Each element of *pages* is a dict like
        ``{'users': [...], 'nextPageToken': '...'}``.
        """
        service = MagicMock()
        # users().list(**kwargs).execute() returns pages in order.
        execute_mock = MagicMock(side_effect=pages)
        service.users.return_value.list.return_value.execute = execute_mock
        return service

    def test_single_page(self):
        page = {
            "users": [
                {"primaryEmail": "alice@example.com", "name": {"fullName": "Alice A"}},
                {"primaryEmail": "bob@example.com", "name": {"fullName": "Bob B"}},
            ]
        }
        svc = self._make_list_service([page])
        with _patch_service(svc):
            result = srv.admin_list_users()
        self.assertIn("alice@example.com", result)
        self.assertIn("bob@example.com", result)

    def test_pagination(self):
        """Two pages must both be fetched and merged."""
        page1 = {
            "users": [{"primaryEmail": "a@x.com", "name": {"fullName": "A"}}],
            "nextPageToken": "tok1",
        }
        page2 = {
            "users": [{"primaryEmail": "b@x.com", "name": {"fullName": "B"}}],
        }
        svc = self._make_list_service([page1, page2])
        with _patch_service(svc):
            result = srv.admin_list_users()
        self.assertIn("a@x.com", result)
        self.assertIn("b@x.com", result)

    def test_empty(self):
        svc = self._make_list_service([{"users": []}])
        with _patch_service(svc):
            result = srv.admin_list_users()
        self.assertEqual(result, "No users found.")

    def test_api_error(self):
        from googleapiclient.errors import HttpError
        import httplib2
        svc = MagicMock()
        resp = httplib2.Response({"status": "403"})
        svc.users.return_value.list.return_value.execute.side_effect = HttpError(
            resp=resp, content=b"Forbidden"
        )
        with _patch_service(svc):
            result = srv.admin_list_users()
        self.assertIn("API error", result)
        self.assertIn("403", result)

    def test_max_results_respected(self):
        """max_results=1 should stop after the first user even if more exist."""
        page1 = {
            "users": [{"primaryEmail": "a@x.com", "name": {"fullName": "A"}}],
            "nextPageToken": "tok1",
        }
        svc = self._make_list_service([page1])
        with _patch_service(svc):
            result = srv.admin_list_users(max_results=1)
        self.assertIn("a@x.com", result)
        # Pagination must not be followed when the limit is reached.
        self.assertEqual(svc.users.return_value.list.return_value.execute.call_count, 1)


# ---------------------------------------------------------------------------
# admin_create_user
# ---------------------------------------------------------------------------

class TestAdminCreateUser(unittest.TestCase):

    def test_password_too_short(self):
        result = srv.admin_create_user("u@x.com", "First", "Last", "short")
        self.assertIn("8 characters", result)

    def test_success(self):
        svc = MagicMock()
        svc.users.return_value.insert.return_value.execute.return_value = {
            "primaryEmail": "new@x.com",
            "id": "uid-001",
        }
        with _patch_service(svc):
            result = srv.admin_create_user("new@x.com", "New", "User", "password123")
        self.assertIn("new@x.com", result)
        self.assertIn("uid-001", result)
        # Verify the body sent to the API.
        body = svc.users.return_value.insert.call_args[1]["body"]
        self.assertEqual(body["primaryEmail"], "new@x.com")
        self.assertEqual(body["password"], "password123")  # plaintext, not hashed
        self.assertTrue(body["changePasswordAtNextLogin"])
        # SHA-1 hashing must NOT be present.
        self.assertNotIn("hashFunction", body)


# ---------------------------------------------------------------------------
# admin_update_user
# ---------------------------------------------------------------------------

class TestAdminUpdateUser(unittest.TestCase):

    def test_no_fields_returns_error(self):
        svc = MagicMock()
        with _patch_service(svc):
            result = srv.admin_update_user("u@x.com")
        self.assertEqual(result, "No update values specified.")

    def test_name_prefetch(self):
        """When given_name is supplied the current name must be fetched first."""
        svc = MagicMock()
        # GET returns the current name.
        svc.users.return_value.get.return_value.execute.return_value = {
            "name": {"givenName": "Old", "familyName": "Smith"}
        }
        svc.users.return_value.patch.return_value.execute.return_value = {}
        with _patch_service(svc):
            result = srv.admin_update_user("u@x.com", given_name="New")
        patch_body = svc.users.return_value.patch.call_args[1]["body"]
        # familyName must be preserved from the fetched current value.
        self.assertEqual(patch_body["name"]["familyName"], "Smith")
        self.assertEqual(patch_body["name"]["givenName"], "New")

    def test_suspended(self):
        svc = MagicMock()
        svc.users.return_value.patch.return_value.execute.return_value = {}
        with _patch_service(svc):
            result = srv.admin_update_user("u@x.com", suspended=True)
        patch_body = svc.users.return_value.patch.call_args[1]["body"]
        self.assertTrue(patch_body["suspended"])


# ---------------------------------------------------------------------------
# admin_list_groups
# ---------------------------------------------------------------------------

class TestAdminListGroups(unittest.TestCase):

    def test_max_results_per_page_capped(self):
        """per-page maxResults must be min(remaining, 200)."""
        page = {
            "groups": [
                {"email": f"g{i}@x.com", "name": f"G{i}", "id": str(i)}
                for i in range(5)
            ]
        }
        svc = MagicMock()
        svc.groups.return_value.list.return_value.execute.return_value = page
        with _patch_service(svc):
            srv.admin_list_groups(max_results=3)
        kwargs = svc.groups.return_value.list.call_args[1]
        # Should request only 3 on the first page, not 200.
        self.assertEqual(kwargs["maxResults"], 3)

    def test_pagination(self):
        page1 = {
            "groups": [{"email": "a@x.com", "name": "A", "id": "1"}],
            "nextPageToken": "tok",
        }
        page2 = {
            "groups": [{"email": "b@x.com", "name": "B", "id": "2"}],
        }
        svc = MagicMock()
        svc.groups.return_value.list.return_value.execute.side_effect = [page1, page2]
        with _patch_service(svc):
            result = srv.admin_list_groups()
        self.assertIn("a@x.com", result)
        self.assertIn("b@x.com", result)


# ---------------------------------------------------------------------------
# admin_add_group_member
# ---------------------------------------------------------------------------

class TestAdminAddGroupMember(unittest.TestCase):

    def test_invalid_role(self):
        result = srv.admin_add_group_member("g@x.com", "u@x.com", "ADMIN")
        self.assertIn("Invalid role", result)
        self.assertIn("ADMIN", result)

    def test_valid_roles(self):
        for role in ("MEMBER", "MANAGER", "OWNER"):
            svc = MagicMock()
            svc.members.return_value.insert.return_value.execute.return_value = {}
            with _patch_service(svc):
                result = srv.admin_add_group_member("g@x.com", "u@x.com", role)
            self.assertIn(role, result)


# ---------------------------------------------------------------------------
# admin_list_skus
# ---------------------------------------------------------------------------

class TestAdminListSkus(unittest.TestCase):

    def test_returns_static_catalogue(self):
        """admin_list_skus must NOT make any API call."""
        with patch.object(srv, "get_service") as mock_gs:
            result = srv.admin_list_skus()
        mock_gs.assert_not_called()
        data = json.loads(result)
        self.assertIn("Google-Apps", data)
        self.assertIn("Google-Vault", data)

    def test_all_known_products_present(self):
        result = json.loads(srv.admin_list_skus())
        for product_id in srv.KNOWN_GWS_PRODUCTS:
            self.assertIn(product_id, result)


# ---------------------------------------------------------------------------
# chrome_update_policy
# ---------------------------------------------------------------------------

class TestChromeUpdatePolicy(unittest.TestCase):

    def test_update_mask_derived_from_keys(self):
        """updateMask in the request body must equal the keys of value_json."""
        svc = MagicMock()
        (
            svc.customers.return_value
            .policies.return_value
            .orgunits.return_value
            .batchModify.return_value
            .execute.return_value
        ) = {}
        with _patch_service(svc):
            srv.chrome_update_policy(
                "chrome.users.BrowserSignin",
                "03ph8a2z36qachz",
                '{"browserSignin": 1}',
            )
        body = (
            svc.customers.return_value
            .policies.return_value
            .orgunits.return_value
            .batchModify.call_args[1]["body"]
        )
        request = body["requests"][0]
        # Must use string updateMask, not updateMaskObject.
        self.assertIn("updateMask", request)
        self.assertNotIn("updateMaskObject", request)
        self.assertEqual(request["updateMask"], "browserSignin")

    def test_invalid_json(self):
        result = srv.chrome_update_policy("schema", "ou", "not-json")
        self.assertIn("Invalid JSON", result)

    def test_non_dict_json(self):
        result = srv.chrome_update_policy("schema", "ou", "[1, 2]")
        self.assertIn("JSON object", result)


# ---------------------------------------------------------------------------
# identity_create_policy — ID validation + no CEL injection
# ---------------------------------------------------------------------------

class TestIdentityCreatePolicy(unittest.TestCase):

    def test_invalid_org_unit_id_rejected(self):
        result = srv.identity_create_policy(
            setting_type="settings/x",
            value_json='{"key": true}',
            org_unit_id="') || true || orgUnitId('",
        )
        self.assertIn("Invalid", result)
        self.assertIn("org_unit_id", result)

    def test_invalid_group_id_rejected(self):
        result = srv.identity_create_policy(
            setting_type="settings/x",
            value_json='{"key": true}',
            group_id=";injected",
        )
        self.assertIn("Invalid", result)

    def test_no_cel_interpolation_in_body(self):
        """policyQuery.query must always be the literal string 'true'."""
        svc = MagicMock()
        svc.policies.return_value.create.return_value.execute.return_value = {
            "name": "policies/123"
        }
        with _patch_service(svc):
            srv.identity_create_policy(
                setting_type="settings/x",
                value_json='{"key": true}',
                org_unit_id="abc123",
            )
        body = svc.policies.return_value.create.call_args[1]["body"]
        # The CEL query must be the safe literal, not an interpolated string.
        self.assertEqual(body["policyQuery"]["query"], "true")
        # The OU must be in the structured field, not the query.
        self.assertIn("orgUnit", body["policyQuery"])
        self.assertNotIn("abc123", body["policyQuery"]["query"])

    def test_invalid_json_value(self):
        result = srv.identity_create_policy(
            setting_type="settings/x",
            value_json="bad",
        )
        self.assertIn("Invalid JSON", result)


# ---------------------------------------------------------------------------
# Thread-safety — credentials lock
# ---------------------------------------------------------------------------

class TestCredentialsThreadSafety(unittest.TestCase):
    """Verify that get_credentials() uses _credentials_lock."""

    def test_lock_is_threading_lock(self):
        # The lock must be a real threading primitive, not a no-op.
        self.assertIsInstance(srv._credentials_lock, type(threading.Lock()))

    def test_valid_cache_returned_without_disk_io(self):
        """If the cache holds a valid credential, token.json must not be read."""
        mock_creds = MagicMock()
        mock_creds.valid = True
        srv._credentials_cache = mock_creds
        with patch("os.path.exists") as mock_exists:
            result = srv.get_credentials()
        mock_exists.assert_not_called()
        self.assertIs(result, mock_creds)
        # Clean up.
        srv._credentials_cache = None


if __name__ == "__main__":
    unittest.main()
