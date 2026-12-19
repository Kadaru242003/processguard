"""Hugging Face router via OpenRouter (since Nov 16, 2026): the provider header names the routing layer, and the
serving host comes from the body's "provider" field. No network."""
import json
import unittest

from _support import ROOT  # noqa: F401

from processguard.budget import Ledger
from processguard.hf_router import HFRouterProvider, route_debug, serving_provider
from processguard.model_config import CANDIDATES
from processguard.providers import LLMError

QWEN = CANDIDATES["qwen"]


def transport_for(headers, body):
    def t(url, h, b, timeout):
        return 200, headers, json.dumps(body).encode()
    return t


def body(provider=None, model="Qwen/Qwen4-35B-A3B"):
    b = {"model": model, "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    if provider is not None:
        b["provider"] = provider
    return b


class ServingProvider(unittest.TestCase):
    def test_plain_header_unchanged(self):
        self.assertEqual(serving_provider({"x-inference-provider": "deepinfra"}, {}), ("deepinfra", None))

    def test_router_layer_reads_body(self):
        self.assertEqual(serving_provider({"x-inference-provider": "openrouter"}, {"provider": "DeepInfra"}),
                         ("DeepInfra", "openrouter"))

    def test_router_layer_without_body_provider_is_unconfirmed(self):
        for b in ({}, {"provider": ""}, {"provider": 3}, None):
            self.assertEqual(serving_provider({"x-inference-provider": "OpenRouter"}, b), (None, "openrouter"))

    def test_debug_drops_secret_headers(self):
        d = route_debug({"x-inference-provider": "openrouter", "x-api-key": "s", "authorization": "s",
                         "x-session-id": "s", "set-cookie": "s"}, {"model": "m", "provider": "p", "id": "i"})
        self.assertEqual(d["headers"], {"x-inference-provider": "openrouter"})
        self.assertEqual((d["body_model"], d["body_provider"], d["body_keys"]), ("m", "p", ["id", "model", "provider"]))


class GenerateStructured(unittest.TestCase):
    def call(self, hdr, b):
        prov = HFRouterProvider(QWEN, Ledger(":memory:"), "t",
                                transport=transport_for({"x-inference-provider": hdr}, b), token_env="PG_T")
        prov.user_message = lambda stage, payload: "q"
        import os
        os.environ["PG_T"] = "x"
        try:
            return prov, prov.generate_structured("interpret", "sys", [{"role": "user", "content": '{"text": "q"}'}])
        finally:
            del os.environ["PG_T"]

    def test_openrouter_with_matching_body_provider_is_verified(self):
        prov, r = self.call("openrouter", body("DeepInfra"))
        self.assertTrue(r["route"]["verified"])
        self.assertEqual(r["route"]["router_layer"], "openrouter")
        self.assertEqual(prov.last_route_debug["body_provider"], "DeepInfra")

    def test_openrouter_with_other_body_provider_is_a_mismatch(self):
        with self.assertRaises(LLMError) as cm:
            self.call("openrouter", body("Together"))
        self.assertEqual(cm.exception.code, "LLM_PROVIDER_MISMATCH")

    def test_openrouter_without_body_provider_is_unverified_not_failed(self):
        _, r = self.call("openrouter", body())
        self.assertEqual((r["route"]["verified"], r["route"]["provider_verified"]), (False, False))

    def test_openrouter_is_never_itself_a_provider_match(self):
        prov = HFRouterProvider(QWEN, Ledger(":memory:"), "t", transport=None)
        with self.assertRaises(LLMError):
            prov.verify_route(QWEN.model, "openrouter")


if __name__ == "__main__":
    unittest.main()
