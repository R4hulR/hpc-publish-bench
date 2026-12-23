# Runs an agent CLI where the only project files it can see are the mounted run directory.
FROM node:22-bookworm
RUN npm install -g @anthropic-ai/claude-code@2.1.355 @openai/codex@0.179.0
# No account connectors, saved memory, plugins, web search or self-updates.
ENV ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 \
    DISABLE_AUTOUPDATER=1 PYTHONDONTWRITEBYTECODE=1
USER node
RUN mkdir -p ~/.codex && printf '%s\n' 'web_search = "disabled"' '[features]' \
    'apps = false' 'plugins = false' 'memories = false' > ~/.codex/config.toml
WORKDIR /work
CMD ["bash"]
