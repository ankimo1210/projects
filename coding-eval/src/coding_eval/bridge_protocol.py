"""What both ends of the bridge's Unix socket agree on, besides the shape of the messages.

`coding_eval.bridge` (in the harness process) and `coding_eval.mcp_bash` (in the CLI's process
tree) each import this module. It is kept apart from `bridge` because the MCP server must not
import anything heavy: `bridge` pulls in mini-swe-agent.
"""

# A request or a reply is one line of JSON, as long as it needs to be: asyncio's default limit of
# 64 KiB per line is too little for both. A command can run to 100 KB. mini's observation reaches
# about 120,000 characters for non-BMP text (docs/interfaces.md section 7), and as JSON, with its
# backslashes escaped again, 140 KB.
MAX_LINE_BYTES = 2**24
