import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import main

class FullContextTests(unittest.TestCase):
    def test_all_knowledge(self):
        for question in ["Hi", "All career experience", "Apa itu React?"]:
            messages = main.prepare_chat_context(question, main.DATA, [])
            for doc in main.DATA:
                self.assertIn(doc["content"], messages[0]["content"])
            self.assertEqual(messages[-1]["content"], question)
    def test_history(self):
        messages = main.prepare_chat_context("next", main.DATA, [main.PreviousMessage(role="user",content="first"),main.PreviousMessage(role="system",content="bad")])
        self.assertEqual([m["role"] for m in messages], ["system","user","user"])
    def test_health(self):
        self.assertEqual(TestClient(main.app).get("/health").json()["architecture"],"full_context")
    def test_chat(self):
        with patch.dict(main.os.environ, {"LLM_API_KEY":"test"}), patch.object(main,"classify_scope",return_value="ALLOW_EN"), patch.object(main,"call_llm",return_value=("answer","stop")) as llm:
            response=TestClient(main.app).post("/chat",json={"message":"All jobs"})
            self.assertEqual(response.json()["retrieval_mode"],"full_context")
            self.assertEqual(llm.call_args.args[1],main.DATA)
    def test_stream_without_key(self):
        with patch.dict(main.os.environ, {"LLM_API_KEY":""}):
            response=TestClient(main.app).post("/chat/stream",json={"message":"All jobs"})
            self.assertIn('"type": "done"',response.text)
            self.assertIn("unavailable",response.text)
    def test_budget(self):
        with patch.dict(main.os.environ, {"MAX_KNOWLEDGE_CHARS":"1"}):
            with self.assertRaises(ValueError):
                main.prepare_chat_context("hi",main.DATA,[])
