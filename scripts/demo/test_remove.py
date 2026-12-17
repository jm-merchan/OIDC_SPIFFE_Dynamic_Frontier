"""Comprobaciones de retirada con un estado temporal y servicios simulados."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import serie
from verify_inventory import Verify


class RemoveTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.state = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(serie, "STATE", self.state))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(patch.object(serie, "owned_process", return_value=False))
        self.guard = stack.enter_context(patch.object(serie, "check_cluster"))
        self.volume = stack.enter_context(patch.object(serie, "minikube_volume", return_value=None))
        self.stop = stack.enter_context(patch.object(serie, "stop"))
        self.remote = stack.enter_context(patch.object(serie, "Verify")).return_value
        self.entries = [("user", "alice", "fixture", "", "")]
        self.remote.inventory.return_value = self.entries.copy()
        self.remote.remove.side_effect = lambda entries: self.remote.inventory.return_value.clear()
        self.validator = {"validator": "existing-user", "hint": {"username": "demo@example.invalid", "realm": "test"}}
        (self.state / "ciba.json").write_text(json.dumps({**self.validator, "secret": "fixture"}))
        self.retained = [".env", "vault.hclic", "oracle.json", "openai-serie.json", "user-file"]
        for name in self.retained:
            (self.state / name).write_text("fixture")

    def test_preview_reads_inventory_without_mutating(self):
        before = set(self.state.iterdir())
        serie.remove(True)
        self.assertEqual(set(self.state.iterdir()), before)
        self.remote.inventory.assert_called_once()
        self.stop.assert_not_called()
        self.remote.remove.assert_not_called()

    def test_delete_uses_remove_with_and_without_preview(self):
        for flags in ([], ["--dry-run"]):
            with self.subTest(flags=flags), patch("sys.argv", ["demo.sh", "delete", *flags]), patch.object(serie, "remove") as remove:
                serie.main()
                remove.assert_called_once_with(bool(flags))

    def test_foreign_cluster_prevents_every_mutation(self):
        self.guard.side_effect = ValueError("foreign namespace")
        with self.assertRaisesRegex(ValueError, "foreign namespace"):
            serie.remove(False)
        self.remote.inventory.assert_not_called()
        self.stop.assert_not_called()

    def test_interrupted_removal_keeps_inventory_for_retry(self):
        self.remote.remove.side_effect = OSError("offline")
        with self.assertRaises(OSError):
            serie.remove(False)
        self.assertTrue((self.state / "ciba.json").exists())
        self.remote.remove.side_effect = lambda entries: self.remote.inventory.return_value.clear()
        serie.remove(False)
        self.assertFalse((self.state / "ciba.json").exists())
        self.assertEqual(json.loads((self.state / "validador.json").read_text()), self.validator)
        for name in self.retained:
            self.assertEqual((self.state / name).read_text(), "fixture")

    def test_removes_matching_residual_node_volume(self):
        serie.put(self.state / "retirada-volumen.json", {"profile": serie.PROFILE, "created": "creation-time"})
        self.volume.side_effect = ["creation-time", "creation-time", None]
        with patch.object(serie, "command") as command:
            serie.remove(False)
            command.assert_called_once_with(["podman", "volume", "rm", serie.PROFILE])

    def test_volume_replaced_during_teardown_is_preserved(self):
        serie.put(self.state / "retirada-volumen.json", {"profile": serie.PROFILE, "created": "old"})
        self.volume.side_effect = ["old", "new"]
        with patch.object(serie, "command") as command, self.assertRaisesRegex(ValueError, "cambiado"):
            serie.remove(False)
        command.assert_not_called()

    def test_orphan_volume_without_local_receipt_is_preserved(self):
        self.volume.return_value = "outside-this-installation"
        with self.assertRaisesRegex(ValueError, "perfil privado"):
            serie.remove(False)
        self.stop.assert_not_called()

    def test_remote_identity_rechecked_before_delete(self):
        client = Verify.__new__(Verify)
        client.state = self.state
        client.admin = "fixture-admin"
        with patch.object(client, "call", return_value={
            "id": "fixture", "userName": "alice", "emails": [{"value": "alice@example.invalid"}],
            "urn:ietf:params:scim:schemas:extension:ibm:2.0:User": {"realm": "workforce"},
        }) as call:
            with self.assertRaisesRegex(ValueError, "inventario"):
                client.remove(self.entries)
            call.assert_called_once_with("/v2.0/Users/fixture", missing=True)


if __name__ == "__main__":
    unittest.main()
