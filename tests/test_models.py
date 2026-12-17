from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from pavilion.connections import ConnectedModel, Connections, discover_models, ProviderError


class Models(TestCase):
    def test_nvidia(self):
        entry = Connections().add({"preset":"nvidia", "key":"dummy-test"})
        with patch.object(ConnectedModel, "open", return_value=BytesIO(b'{"data":[{"id":"z/b"},{"id":"a/b"},{"id":"z/b"}]}')) as send:
            self.assertEqual(discover_models(entry), ["a/b","z/b"])
            request = send.call_args.args[0]
            self.assertEqual(request.full_url, "https://integrate.api.nvidia.com/v1/models")
            self.assertEqual(request.get_header("Authorization"), "Bearer dummy-test")
            self.assertEqual(request.get_method(), "GET")

    def test_rejected(self):
        entry = Connections().add({"preset":"nvidia", "key":"dummy-test"})
        with patch.object(ConnectedModel, "open", side_effect=HTTPError(entry.endpoint,401,"dummy-test",{},None)):
            with self.assertRaisesRegex(ProviderError,"Access denied") as error:
                discover_models(entry)
            self.assertNotIn("dummy-test",str(error.exception))
