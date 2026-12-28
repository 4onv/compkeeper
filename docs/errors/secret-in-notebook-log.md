# A token or API key printed in a Kaggle notebook log

A notebook printed something like a Hugging Face token, an OpenAI or Anthropic key, a Kaggle token or a webhook URL.
If the notebook is public, its log is public too, and anyone can copy the key.

## Fix

Revoke the key with whoever issued it and make a new one. Keep keys in Kaggle Secrets (Add-ons, Secrets) and don't
print them.

With ck: when a tracked run ends ck scans the log and alerts (`kernel.secret`) with the kind and line, shown masked
like `hf_ab...9z`. The copy ck saves and everything it prints are masked too.
