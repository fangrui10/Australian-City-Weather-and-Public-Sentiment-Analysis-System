export VLLM_API_KEY="ccc_team55"
echo "API key: $VLLM_API_KEY"

vllm serve /root/autodl-tmp/qwen3.5-9b4bit \
  --host 0.0.0.0 \
  --port 6006 \
  --served-model-name qwen3.5-9b4bit \
  --api-key "$VLLM_API_KEY" \
  --dtype auto \
  --trust-remote-code \
  --gpu-memory-utilization 0.9 \
  --max-model-len 2048 \
  --language-model-only \
  --enable-prefix-caching \
  --default-chat-template-kwargs '{"enable_thinking": false}' \