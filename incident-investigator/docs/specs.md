# Incident Investigator — Specifications

## Purpose and Capabilities

Build an AI agent that helps engineers investigate incidents affecting applications, systems, infrastructure, and platform components. The agent gathers evidence, develops and tests hypotheses, explains findings, and recommends next steps. When it cannot establish a cause, it identifies uncertainty and missing evidence.

The mechanisms for evaluating investigation reliability are not yet defined. The design phase must propose an evaluation approach and criteria.

## Components

### Core Agent Capabilities

OpenCode provides the agentic loop, native tools, and custom tool integrations. It is packaged in a container image and runs as a container.

### Tools

The initial toolset is specific to this investigator and includes:

- **OpenCode tools:** Built-in capabilities such as web search and web fetch.
- **Operator-provided tools:** MCP integrations, scripts, and command-line tools or interpreters such as Bash and Python.

Tools enable the agent to retrieve investigation data from sources such as logging and alerting systems, transform that data for use in the model context, and persist outputs to long-term storage.

The packaged MCP integrations are Prometheus, OpenSearch, and Kubernetes. A simple application catalog is a JSON document served over HTTP and fetched with curl. Alertmanager is not an agent integration. Additional integrations require deliberate implementation changes, not a generic setup framework.

The operator installs and configures tools at image build time. Adding or updating integrations requires a new image build; users supply the credentials needed to run them.

## Configuration

### OpenCode Configuration

- Package complete OpenCode configuration, MCP definitions, model settings, and common integration settings in the image, excluding credentials.
- Users cannot replace or extend OpenCode configuration at runtime. The operator adds integrations and changes common settings through image builds.
- Package model profiles selected at startup, for example Anthropic and OpenAI. Each profile assigns models to the main investigation, internal lightweight tasks, and supported subagents. Require credentials only for the selected providers.
- Profiles select models only; they cannot change tools, instructions, permissions, or data-source access. Environment-profile selection remains out of scope.

### Tools Configuration

The operator packages tool-specific configuration, including endpoints and permissions, under `/opt/investigator/config/` or another explicit image path. The design must support different tools and configuration formats without requiring users to prepare those files.

Tools read packaged configuration and consume runtime credentials directly. OpenCode starts MCP servers through their documented entrypoints. Do not add wrappers, individual setup/check programs, generic script discovery, or a general validation framework. Model profiles and additive instruction merging remain supported.

### Access Credentials

- Supply credentials only at runtime through environment variable injection or files in a temporary memory-backed filesystem, such as `tmpfs`. Environment variables are preferred.
- Tools consume credentials directly. Runtime credential files, including the investigator-only kubeconfig, must remain on a temporary memory-backed filesystem.
- Credentials must not appear in container images, persistent files, logs, tool outputs, model context, responses, or saved incident records.

### Agent Instructions

- **Main instructions:** General investigation approach, environment context, operator preferences, response formatting, and action boundaries.
- **Tool usage instructions:** Which tools to use and how to query them, such as identifying application logs or retrieving metrics.

Store main investigation guidance under `instructions/main/` and tool usage guidance under `instructions/tools/`. Each directory can contain multiple UTF-8 text files. Merge all files at image build time, main first and tools second, sorting paths lexically within each group. Startup provides the prebuilt result to OpenCode. Instruction sources are additive; none overrides or replaces another.

## Constraints and Boundaries

### Security and Permissions

- Allow the agent to execute local tools, including Bash and Python, with full tool-execution permissions within its container. This does not require privileged container mode or host access.
- Configure OpenCode tool permissions through OpenCode settings. Operators provide the required network connectivity, firewall rules, and proxy access.
- Define MCP tool permissions through the relevant server configuration.
- Restrict access to external systems first through least-privilege permissions on service accounts. OpenCode and MCP tool permissions provide additional restrictions; they do not replace service-account controls.

## Running and Using the Agent

- The user starts the preconfigured image, optionally selecting a model profile and supplying credentials, including the investigator-only kubeconfig. No additional tool configuration or instructions are required.
- Startup validates the selected configuration and presence of required environment variables, installs the prebuilt instructions, and starts OpenCode. Missing required settings prevent startup; external-system outages do not.
- Container health reflects OpenCode availability only. Do not run automatic model or integration probes; tool failures are reported during investigations. Development tests verify the specific packaged integrations without exposing credentials.
- OpenCode runs as an HTTP server bound to localhost. The local deployment uses host networking to access monitoring endpoints exposed on the workstation.
- The user connects an OpenCode client to the local server endpoint to submit requests and interact with the agent.
- Run the single container with a documented `docker run` command; no Compose deployment is required. Kubernetes access uses a dedicated read-only kubeconfig supplied at runtime, not the lab administrator identity.

## Sessions and Short-Term Memory

- The initial implementation runs locally for one user. Shared-server session management for multiple users is outside this phase's scope.
- OpenCode's native session context provides short-term memory for each investigation.
- Persist native session history and investigation files through host directory mounts so replacing the container retains them. Keep persisted state outside Git and reuse the same mounts with the replacement container.
- The user manages parallel investigations as separate OpenCode sessions through the client. No custom session-tracking mechanism is required initially.
