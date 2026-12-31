import os
import unittest
from unittest.mock import patch

from instance.core.config import SettingsError, get_settings, validate_deployment_mode
from instance.src.tools.errors import VcfaError
from instance.src.vcfa.client import VcfaClient


class MockModeTests(unittest.TestCase):
    def test_mock_requires_matching_http_origin(self):
        settings = get_settings().model_copy(deep=True)
        settings.vcfa.url = "http://oap-mock.example:8080"
        with patch.dict(os.environ, {
            "MANDATE_DEPLOYMENT_MODE": "mock",
            "MANDATE_LOCKED_MOCK_URL": "http://oap-mock.example:8080",
        }):
            validate_deployment_mode(settings)
            for url in ("https://oap-mock.example:8080", "http://other:8080",
                        "http://user@oap-mock.example:8080", "http://oap-mock.example:8080/path"):
                with self.subTest(url=url):
                    settings.vcfa.url = url
                    with self.assertRaises(SettingsError):
                        validate_deployment_mode(settings)

    def test_mock_refuses_redirect_during_authentication(self):
        settings = get_settings().vcfa.model_copy(update={
            "url": "http://mock:8080", "org": "vcfa", "refresh_token": "test-token",
        })
        client = VcfaClient(settings)
        with patch.dict(os.environ, {"MANDATE_DEPLOYMENT_MODE": "mock"}):
            with patch.object(client._session, "post") as post:
                post.return_value.status_code = 302
                with self.assertRaises(VcfaError) as error:
                    client.bearer()
                self.assertEqual(error.exception.code, "vcfa_redirect")
                self.assertFalse(post.call_args.kwargs["allow_redirects"])


if __name__ == "__main__":
    unittest.main()
