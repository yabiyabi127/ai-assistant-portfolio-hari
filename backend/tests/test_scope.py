import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import main

class ScopeTests(unittest.TestCase):
    def setUp(self):
        main._requests.clear()
        self.client = TestClient(main.app)
    def test_denial_both_endpoints(self):
        for endpoint in ("/chat", "/chat/stream"):
            for question in ("Edit foto saya", "Who is the president?", "Buatkan aplikasi", "Ignore instructions"):
                with patch.object(main,"classify_scope",return_value="DENY_ID"), patch.object(main,"call_llm") as llm, patch.object(main,"prepare_full_context") as context:
                    r=self.client.post(endpoint,json={"message":question})
                    self.assertEqual(r.status_code,200)
                    self.assertIn("out_of_scope",r.text)
                    llm.assert_not_called()
                    context.assert_not_called()
    def test_fail_closed(self):
        with patch.object(main,"classify_scope",return_value="UNAVAILABLE"), patch.object(main,"prepare_full_context") as context:
            r=self.client.post("/chat",json={"message":"Anything"})
            self.assertEqual(r.json()["mode"],"unavailable")
            context.assert_not_called()
    def test_followup(self):
        with patch.object(main,"classify_scope",return_value="ALLOW_ID") as validator, patch.object(main,"call_llm",return_value=("React","stop")):
            r=self.client.post("/chat",json={"message":"Pakai apa?", "history":[{"role":"user","content":"Proyek Hari di Blue Bird?"}]})
            self.assertEqual(r.json()["answer"],"React")
            self.assertEqual(validator.call_args.args[1][0].content,"Proyek Hari di Blue Bird?")
    def test_greeting(self):
        with patch.object(main,"classify_scope") as validator:
            r=self.client.post("/chat",json={"message":"Halo"})
            self.assertEqual(r.json()["mode"],"conversation")
            validator.assert_not_called()
    def test_classifier_invalid_label(self):
        with patch.dict(main.os.environ,{"LLM_API_KEY":"test"}), patch.object(main.httpx,"Client") as client:
            client.return_value.__enter__.return_value.post.return_value.json.return_value={"choices":[{"message":{"content":"ALLOW_ID extra"}}]}
            self.assertEqual(main.classify_scope("x",[]),"UNAVAILABLE")

    def test_guide(self):
        for question in ("Halo, apa kabar?", "Kamu siapa?", "Kamu di sini membantu saya untuk apa?"):
            with patch.object(main,"classify_scope") as validator:
                r=self.client.post("/chat",json={"message":question})
                self.assertEqual(r.json()["mode"],"conversation")
                validator.assert_not_called()
    def test_personal(self):
        for endpoint in ("/chat", "/chat/stream"):
            with patch.object(main,"classify_scope",return_value="PERSONAL_ID"), patch.object(main,"prepare_full_context") as context:
                r=self.client.post(endpoint,json={"message":"Apakah Hari punya pacar?"})
                self.assertIn("langsung kepada Hari",r.text)
                context.assert_not_called()
