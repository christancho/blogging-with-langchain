# LangGraph Blog Generation System

An automated blog post generation system built with LangGraph, LangChain, and Claude AI. This system generates comprehensive, SEO-optimized blog posts and publishes them to Ghost CMS.

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Running with Docker](#running-with-docker)
- [Usage (CLI)](#usage)
- [Web Interface](#web-interface)
- [API](#api)
- [MCP Server (Claude Desktop)](#mcp-server-claude-desktop)
- [Project Structure](#project-structure)
- [Workflow Details](#workflow-details)
- [Social Media Notifications](#social-media-notification-system)
- [Running Tests](#running-tests)
- [Configuration Options](#configuration-options)
- [LangSmith Tracing](#langsmith-tracing-optional)
- [Troubleshooting](#troubleshooting)
- [Cost Estimates](#cost-estimates)

## Features

- **Automated Research**: Uses Brave Search API to gather current information and generate headline candidates
- **Audience Analysis**: Identifies target reader persona, pain points, and content angle before writing
- **AI-Powered Writing**: Generates comprehensive 3,500+ word articles with compelling hooks, storytelling, and authentic voice
- **Fact Checking**: Verifies factual claims against web sources after writing, with a revision loop (max 3 attempts)
- **Tone Presets**: Choose from built-in tone presets (`conversational`, `expert_casual`, `storyteller`, `practical`, `thought_leader`) or define your own
- **Custom Instructions**: Provide per-article instructions to guide the content direction
- **Session Notes**: Optional hands-on session brief that becomes the post's foundation — drives research queries and priority URLs, and the writer builds the article on it in first person
- **Per-Step Model & Reasoning Effort**: Each LLM step can use its own model (default: the global model; set `model` to `null` to reset) plus its own reasoning effort and temperature, sent according to what that step's model supports
- **SEO Optimization**: Automatically optimizes content for search engines with excerpt support
- **Ghost CMS Integration**: Publishes directly to Ghost CMS with full metadata (title, excerpt, meta description, tags)
- **Editor Approval Gate**: LLM-based editorial review scoring cohesiveness, hook quality, storytelling, and authentic voice
- **Revision Loop**: Failed articles automatically route back to writer with specific, actionable feedback (max 3 attempts)
- **Forced Publishing**: Articles exceeding max revisions force-publish with editor's note explaining unresolved issues
- **Auto-Publish Toggle**: With auto-publish off, approved articles stop before the publisher so you can review and publish manually from the UI
- **Visual Recommendations**: Formatter suggests where to add images, charts, tables, and diagrams
- **Quality Assurance**: Built-in content quality checks (word count, inline links, structure, headings, sections)
- **Date-Aware Prompts**: All prompts receive the current date for timely, relevant content
- **Modular Architecture**: Clean, maintainable codebase using LangGraph
- **Claude Desktop (MCP)**: Built-in remote MCP server to generate, review, and publish posts straight from Claude Desktop (OAuth-secured)
- **LangSmith Tracing**: Optional integration for debugging and monitoring

## Architecture

The system uses a LangGraph state graph with 8 nodes and two approval gate workflows:

```
Research → Audience Analysis → Writer → Fact Checker → Formatter → SEO → Editor (Approval Gate)
                                  ↑           |                               ├─→ Approved → Publisher
                                  └───────────┘ (Fact Check Loop, max 3x)    ├─→ Approved, auto-publish off → End (publish manually)
                                                                              └─→ Rejected ↻ Writer (Revision Loop, max 3x)
```

### Workflow Diagram

![Blog Generation Workflow](media/blog_graph.png)

Each node performs a specific task and updates the shared state:

- **Research**: Gathers information via web search (guided by instructions and session notes), generates headline candidates
- **Audience Analysis**: Identifies target reader persona, pain points, goals, and content angle
- **Writer**: Generates comprehensive article with hooks, storytelling, and authentic voice (or revises based on fact checker / editor feedback)
- **Fact Checker**: Verifies factual claims against web sources; routes back to Writer if issues found (max 3 attempts), force-passes if exhausted
- **Formatter**: Normalizes and formats content for readability
  - Fixes heading hierarchy (ensures exactly 1 H1)
  - Cleans up Markdown formatting and spacing
  - Analyzes content and suggests visual element placements (images, charts, tables)
  - Prepares content for SEO and editorial review
- **SEO**: Optimizes for search engines (title, description, excerpt, keywords, tags)
- **Editor**: Quality approval gate with rejection and revision loop
  - Scores cohesiveness, hook quality, storytelling, and authentic voice (0-10 each)
  - Checks mechanical requirements (word count, links, structure, H1, sections)
  - Provides specific, actionable feedback for revisions
  - Allows max 3 revision attempts before forced publishing
  - Sets approval status for conditional routing
- **Publisher**: Publishes to Ghost CMS with complete metadata

## Prerequisites

**Required:**
- Python 3.10+
- OpenRouter API key
- Brave Search API key
- Ghost CMS instance with Admin API access

**Optional:**
- LangSmith API key (for tracing and debugging)

## Installation

1. **Clone the repository**
```bash
cd blogging-with-langchain
```

2. **Create virtual environment**
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. **Install dependencies**
```bash
pip install -r requirements.txt
```

4. **Configure environment variables**

Create a `.env` file in the project root:

```env
# LLM Configuration (OpenRouter)
OPENROUTER_API_KEY=your_openrouter_api_key

# Optional: enables "Auto (JEV)" model routing per step
# TYPESAFE_API_KEY=your_typesafe_api_key

# Brave Search API
BRAVE_SEARCH_API_KEY=your_brave_search_api_key

# Ghost CMS (web app: manage sites under Settings > Sites; GHOST_* seed the first site)
SITES_ENCRYPTION_KEY=your_fernet_key
GHOST_API_KEY=your_ghost_admin_api_key
GHOST_API_URL=https://your-ghost-site.com
GHOST_AUTHOR_ID=your_author_id

# Optional: Customize settings
WORD_COUNT_TARGET=3500
MIN_INLINE_LINKS=10
PUBLISH_AS_DRAFT=true
```

## Running with Docker

The easiest way to run the full stack (API, web UI, and database) is with Docker Compose.

### Prerequisites

- [Docker](https://docs.docker.com/get-docker/) and Docker Compose (or a Compose-compatible PaaS such as [Dokploy](https://dokploy.com))

### Setup

1. **Copy the example env file and fill in your values**

```bash
cp .env.example .env
```

Required variables:

| Variable | Description |
|----------|-------------|
| `POSTGRES_PASSWORD` | Password for the PostgreSQL database |
| `JWT_SECRET` | Secret key for signing JWT tokens |
| `UI_PASSWORD` | Password to log into the web UI |
| `WEB_URL` | Public URL of the web frontend (e.g. `http://localhost:3000`) — used by the API for CORS |
| `OPENROUTER_API_KEY` | Your OpenRouter API key |
| `TYPESAFE_API_KEY` | Optional. Enables Auto (JEV) model routing per step ([details](#auto-jev-routing)) |
| `BRAVE_SEARCH_API_KEY` | Brave Search API key |
| `SITES_ENCRYPTION_KEY` | Fernet key that encrypts each site's Ghost Admin key in Postgres. Required once a site exists. Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Losing it means re-entering every site's key |
| `GHOST_API_KEY` | Ghost Admin API key. Web app: only seeds the first site on migration; CLI: the site it publishes to |
| `GHOST_API_URL` | Your Ghost instance URL (e.g. `https://yoursite.com`). Same role as `GHOST_API_KEY` |
| `GHOST_AUTHOR_ID` | Ghost author ID for published posts. Same role as `GHOST_API_KEY` |
| `LANGCHAIN_TRACING_V2` | Enable LangSmith tracing (`true` / `false`) |
| `LANGCHAIN_API_KEY` | LangSmith API key (required if tracing is enabled) |
| `LANGCHAIN_PROJECT` | LangSmith project name (e.g. `blog-generation`) |
| `CF_ACCESS_TEAM_DOMAIN` | Cloudflare Zero Trust team domain (e.g. `https://your-team.cloudflareaccess.com`) — required in production ([details](#mcp-server-claude-desktop)) |
| `CF_ACCESS_AUD` | AUD tag of the Cloudflare Access application protecting `/mcp` — required in production |

2. **Build and start all services**

```bash
docker compose up -d --build
```

Both `api` and `web` are built from their Dockerfiles (`api/Dockerfile`, `web/Dockerfile`); `db` uses the official Postgres image. The compose file builds from source; prebuilt images are on GHCR (see [Releases](#releases-and-the-maintainers-instance)).

3. **Access the app**

| Service | URL |
|---------|-----|
| Web UI | http://localhost:3000 |
| API | http://localhost:8000 |
| API docs | http://localhost:8000/docs |

### Dokploy (production)

Production is deployed with [Dokploy](https://dokploy.com), which **builds the images from source** on the server (from `api/Dockerfile` / `web/Dockerfile`) — there is no registry to push to.

1. Create a **Docker Compose** service in Dokploy pointing at this repo (using `docker-compose.yml`).
2. Set all environment variables — including `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` — in Dokploy's **Environment** panel; no `.env` file needed. The `api` runs with `ENV=production` and refuses to start if either is missing (see [MCP Server](#mcp-server-claude-desktop)).
3. Add a domain for the `api` service (→ container port `8000`) and for `web` (→ `3000`); Dokploy provisions HTTPS via Traefik/Let's Encrypt. The api's HTTPS URL is your MCP endpoint (`https://<api-host>/mcp`).
4. Enable **auto-deploy**: copy the service's Webhook URL from the Deployments tab into the GitHub repo's webhooks (push events), so merges rebuild and redeploy.

### Releases and the maintainer's instance

Prebuilt multi-arch images are published to GHCR (`ghcr.io/christancho/blogging-with-langchain/{api,web}`): `stable` / `latest` for the current stable release, `vX.Y.Z` for each version. To run without building, replace each `build:` with `image: ghcr.io/christancho/blogging-with-langchain/<api|web>:stable`.

Releases are three buttons in **Actions**: **new release candidate** → **deploy stg** (the maintainer's own instance follows the `stg` tag) → **promote**. See [`docs/git-strategy.md`](docs/git-strategy.md).

### Stopping

```bash
docker compose down
```

To also remove the database volume:

```bash
docker compose down -v
```

## Usage

### Generate a Blog Post

```bash
python main.py "Your blog topic here"
```

**Examples:**
```bash
python main.py "AI and Machine Learning in Healthcare"
python main.py "Introduction to LangGraph and LangChain"
python main.py "Best Practices for Python Web Development"
```

### Customize Blog Tone

Override the default tone using built-in presets or a custom description:

```bash
# Use a preset
python main.py "Your topic" --tone "preset:conversational"
python main.py "Advanced Python Patterns" --tone "preset:expert_casual"
python main.py "AI Strategy Guide" --tone "preset:thought_leader"

# Or use a custom tone description
python main.py "Your topic" --tone "technical and detailed"
python main.py "Getting Started with AI" --tone "educational and accessible"
```

**Built-in tone presets:**
| Preset | Style |
|--------|-------|
| `preset:conversational` | Friendly and approachable, like a knowledgeable friend |
| `preset:expert_casual` | Knowledgeable yet informal, like a senior colleague |
| `preset:storyteller` | Narrative-driven, weaving real-world stories throughout |
| `preset:practical` | Direct, actionable, and results-focused |
| `preset:thought_leader` | Bold, opinionated, and forward-looking |

Or use any custom tone description (e.g., `"conversational and engaging"`, `"technical and detailed"`).

Set the default tone in your `.env` file:
```env
BLOG_TONE=conversational and engaging
```

### Add Custom Instructions

Provide additional guidance for the article generation:

```bash
python main.py "Machine Learning Basics" --instructions "Focus on practical Python examples for beginners"
python main.py "Advanced Python" -i "Target experienced developers, include performance considerations"
python main.py "Web Development" --instructions "Emphasize security best practices throughout"
```

Custom instructions are passed to multiple nodes:
- **Writer**: Influences article structure, focus, and tone
- **SEO**: Guides keyword selection and optimization strategy
- **Editor**: Approval gate — scores the article and runs mechanical checks; approves (to Publisher, or stops if auto-publish is off), rejects back to Writer (max 3 attempts), or force-publishes when revisions are exhausted
- **Publisher**: Saves the article locally and publishes to Ghost CMS with full metadata

### Visualize the Workflow

```bash
python main.py --visualize
```

This generates a visualization of the workflow graph showing all nodes and their connections.

### Enable Debug Mode

```bash
python main.py "Your topic" --debug
```

Displays detailed error traces and debugging information during execution.

## Web Interface

The system includes a Next.js web dashboard for managing blog generation without using the CLI.

### Running the Web Interface

```bash
cd web
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) in your browser.

### Pages

| Page | Description |
|------|-------------|
| **New Post** | Create a new blog generation job: the site to publish to (default preselected), topic, tone, word count, custom instructions, and optional session notes (a hands-on session brief that becomes the post's foundation) |
| **Queue** | View pending and in-progress jobs |
| **History** | Browse completed jobs and their results |
| **Settings** | Set default model, per-step model / reasoning effort / temperature, default tone and word count, auto-publish to Ghost; change password. **Settings > Sites** manages the Ghost blogs (URL, Admin key, author, default, test connection); keys are write-only |

### Authentication

The web interface is password-protected. The default password is set via the `UI_PASSWORD` environment variable (defaults to `changeme` — change this before deploying).

## API

A FastAPI backend provides the HTTP interface between the web UI and the agentic pipeline.

### Running the API

```bash
# From the repo root
uvicorn api.main:app --reload
```

The API runs at [http://localhost:8000](http://localhost:8000). Interactive docs available at `/docs`.

### Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/login` | Authenticate and receive a JWT token |
| `GET` | `/jobs` | List all jobs (newest first) |
| `POST` | `/jobs` | Queue a new blog generation job |
| `GET` | `/jobs/{id}/events` | Stream pipeline logs in real time (Server-Sent Events) |
| `DELETE` | `/jobs/{id}` | Remove a pending job |
| `GET` | `/settings` | Get default tone and word count |
| `PATCH` | `/settings` | Update default tone and word count |
| `POST` | `/settings/password` | Change the UI password |

### Background Worker

The API runs a background worker thread that picks up pending jobs and runs them through the full agentic pipeline. Job status (`pending`, `running`, `completed`, `failed`) and the current node are updated in real time.

### Database

Uses PostgreSQL via SQLAlchemy async. Run migrations with:

```bash
cd api && alembic upgrade head
```

Set `DATABASE_URL` in your `.env`:
```env
DATABASE_URL=postgresql+asyncpg://user:password@localhost:5432/blogforge
```

### Auto (JEV) routing

Each LLM step can pick its model per job instead of using a fixed one. In Settings, choose "Auto (JEV)" in a step's Model column and pick a pool of 2-5 models. JEV (typesafe) scores the pool, using each model's id and OpenRouter price, against the job and the step runs on the best match.

- **Optional:** set `TYPESAFE_API_KEY` on the API/worker. Without it the Auto option is hidden, new Auto saves are rejected, and any step already stored as Auto runs on its fallback model.
- **Settings per step:** `pool` (2-5 distinct model ids), `fallback` (model used when routing fails or confidence is low), and `min_confidence` (0-1, default 0.6). The same block is accepted by `PUT /settings` and the MCP `update_settings` tool: `{"writer": {"model": "auto", "auto": {"pool": ["a/big", "a/small"], "fallback": "...", "min_confidence": 0.6}}}`. Setting a fixed model or `null` drops it.
- **Job logs:** a routed step prints
  `[writer] JEV routing → <model> (p=0.82, confidence 0.71)` followed by a probabilities line (`         big 0.82 · small 0.18`).
  When it falls back it prints `[writer] JEV routing fell back to <model> (low confidence 0.41 < 0.6)` plus the probabilities line, or `[writer] JEV routing failed, using <model> (error: ...)` when the call itself failed.

## MCP Server (Claude Desktop)

The API includes a built-in **remote MCP server** (Model Context Protocol) that lets you generate, review, and publish blog posts directly from **Claude Desktop** — no CLI or web UI needed. It mounts into the same FastAPI app (sharing the process, database, and background worker) and exposes the pipeline as MCP tools at `/mcp` over streamable HTTP.

### Tools

| Tool | Description |
|------|-------------|
| `list_sites` | Blogs a job can publish to (slug, name, URL, default) |
| `generate_blog` | Queue a new job (`topic`, optional `site` slug (default site if omitted), `tone` / `word_count` / `instructions` / `session_notes`, a hands-on session brief that becomes the post's foundation); returns a `job_id` |
| `get_job` | Job status and, once complete, the finished article (content + SEO metadata) for review |
| `list_jobs` | Recent jobs, newest first |
| `get_job_logs` | Captured pipeline logs for a job |
| `publish_blog` | Publish a completed job to its site's Ghost CMS |
| `retry_blog` | Re-queue a failed job |
| `get_settings` / `update_settings` | Read/update default tone, word count, default model, per-step model (`null` resets) / reasoning effort / temperature, auto-publish |

Because generation takes minutes, `generate_blog` is **fire-and-poll**: it queues the job and returns a `job_id`; Claude polls `get_job` and shows you the finished article so you can review it before calling `publish_blog`.

### Authentication

The MCP endpoint is published through a **Cloudflare Tunnel** and protected by **Cloudflare Access with Managed OAuth**. Access acts as the OAuth 2.1 authorization server that Claude's custom connectors require: it handles discovery, client registration, login against your identity provider, and token issuance. There is no auth-server code of our own, and this is separate from the web UI's password/JWT.

Access forwards each allowed request to the origin with a signed JWT in the `Cf-Access-Jwt-Assertion` header. The API validates that JWT on every request to the MCP app (RS256 signature from the team's certs endpoint, issuer = team domain, audience = the application's AUD tag), so a request that reaches the container without passing through Access is still rejected.

| Variable | Description |
|----------|-------------|
| `CF_ACCESS_TEAM_DOMAIN` | Zero Trust team domain, e.g. `https://your-team.cloudflareaccess.com` |
| `CF_ACCESS_AUD` | Application Audience (AUD) tag of the Access application |

> **Fails closed in production:** when `ENV=production`, the API refuses to start if either is unset — it will not silently serve `/mcp` unauthenticated. Outside production it runs unauthenticated with a warning (convenient for local dev).

### Connecting Claude Desktop

1. Route a public hostname (e.g. `mcp.yourdomain.com`) through a Cloudflare Tunnel to the api container's port `8000`.
2. In Cloudflare Zero Trust, add a self-hosted Access application for that hostname, restrict its policy to your own identity, and enable **Managed OAuth** (Advanced settings) with Claude's callback URLs as allowed redirect URIs. Copy the application's AUD tag into `CF_ACCESS_AUD` and your team domain into `CF_ACCESS_TEAM_DOMAIN`.
3. In Claude Desktop → **Settings → Connectors → Add custom connector**, enter `https://mcp.yourdomain.com/mcp` and sign in once through Cloudflare.
4. Ask Claude to write a post (e.g. *"Write a blog about X"*), then review and publish right from the chat.

See [`docs/design/2026-07-17-mcp-server-design.md`](docs/design/2026-07-17-mcp-server-design.md) for the full design.

## Project Structure

```
blogging-with-langchain/
├── agentic/               # LangGraph pipeline (standalone core)
│   ├── config.py          # Configuration settings
│   ├── state.py           # BlogState TypedDict
│   ├── graph.py           # LangGraph state graph definition
│   ├── republish.py       # Republish utility script
│   ├── tools/             # Custom tools
│   │   ├── brave_search.py
│   │   ├── seo_analyzer.py
│   │   ├── html_formatter.py
│   │   ├── ghost_cms.py
│   │   ├── tag_extractor.py
│   │   └── content_analyzer.py
│   ├── prompts/           # Jinja2 prompt templates (all date-aware)
│   │   ├── research.txt
│   │   ├── audience_analysis.txt
│   │   ├── writer.txt
│   │   ├── revision.txt
│   │   ├── seo.txt
│   │   ├── formatter.txt
│   │   └── editor.txt
│   └── nodes/             # LangGraph node functions
│       ├── prompt_loader.py
│       ├── research.py
│       ├── audience_analysis.py
│       ├── writer.py
│       ├── seo.py
│       ├── formatter.py
│       ├── editor.py
│       ├── publisher.py
│       └── __init__.py
├── api/                   # FastAPI HTTP interface
│   ├── alembic/           # Database migrations
│   ├── alembic.ini
│   └── ...
├── web/                   # Next.js frontend
├── main.py                # CLI entry point
├── tests/                 # Unit tests
├── requirements.txt
└── .gitignore
```

## Workflow Details

### 1. Research Node
- Fetches priority URLs found in custom instructions and session notes
- Generates search queries from the topic, instructions, and session notes
- Performs 5-7 web searches using Brave Search API
- Collects 5-10 credible sources
- Generates research summary with source information
- Generates 5-7 headline candidates for the writer to choose from

### 2. Audience Analysis Node
- Identifies the primary reader persona (role, experience level, existing knowledge)
- Surfaces top 3 pain points that brought the reader to search for this topic
- Defines reader goals and desired outcomes
- Recommends content angle and engagement hooks
- Informs the writer to craft content tailored to the target audience

### 3. Writer Node
- Creates comprehensive 3,500+ word article
- **Structured with:** Introduction, 4 main sections, Conclusion
- **Hook requirements (first 2 sentences):**
  - Surprising statistics or facts
  - Thought-provoking questions targeting specific pain points
  - Relatable "you" scenarios
  - Bold, contrarian statements
  - Real-world stories mirroring the reader's struggle
- **Storytelling & Examples (minimum 2 per article):**
  - Concrete real-world examples and case studies
  - Before/after scenarios showing transformation
  - Specific, named examples (companies, tools, projects)
  - Examples that mirror the reader's likely situation
- **Authentic Voice:**
  - Conversational "you" language throughout
  - Honest acknowledgment of complexity
  - Natural rhythm with varied sentence lengths
  - No corporate jargon or filler phrases
- **Engagement strategies:**
  - Strategic bolding of key insights
  - Metaphors and analogies
  - Rhetorical questions
  - Short, scannable paragraphs (2-4 sentences max)
  - Mini-cliffhangers between sections
- **Features:** 10-15 inline citations, headline candidates from research, audience-tailored content
- **Custom instructions:** Applied to influence article direction and focus
- **Session notes:** When provided, they are the article's primary source — the writer tells the story in first person and grounds claims in the notes alongside verified research facts (a verified fact wins on conflict; fact-check corrections override the notes)

### 4. Fact Checker Node
- Verifies factual claims in the article against live web sources using Brave Search
- Identifies inaccurate, outdated, or unverifiable claims
- Routes back to Writer with specific correction feedback if issues found
- Allows max 3 revision attempts before force-passing to Formatter
- Sets `fact_check_status` (`passed`, `failed`, `force_passed`) for conditional routing

### 5. Formatter Node
- Formats content for Ghost CMS
- Ensures proper Markdown syntax
- Fixes heading hierarchy
- Normalizes spacing and line breaks
- Generates visual placement recommendations (hero images, comparison tables, workflow diagrams, charts, screenshots)

### 6. SEO Node
- Generates SEO-optimized title (50-60 chars)
- Creates meta description (150-160 chars)
- **Generates article excerpt** (200-250 chars for listing pages)
- Extracts 5-8 relevant tags
- Identifies 3-5 primary keywords
- Calculates keyword density (targets 1.5-2%)
- **Custom instructions:** Guides keyword selection and optimization strategy

### 7. Editor Node (Approval Gate)

**Editorial Scoring (LLM-based, 0-10 each):**
- Cohesiveness & Flow (must score ≥ 7)
- Hook Quality (must score ≥ 7)
- Storytelling & Examples (must score ≥ 6)
- Authentic Voice (must score ≥ 6)

**Mechanical Requirements (must all pass):**
- ✓ Word count ≥ 95% of target
- ✓ Minimum 10 inline links
- ✓ Exactly 1 H1 heading
- ✓ At least 4 H2 sections

**Approval Paths:**
1. **✅ APPROVED**: All scores meet thresholds and mechanical requirements pass
   - Sets `approval_status: "approved"`
   - Routes to Publisher node — or, when auto-publish to Ghost is off, ends the run so the article can be reviewed and published manually ("Publish to Ghost" in History, or the `publish_blog` MCP tool)

2. **❌ REJECTED + Revisions Available**: Scores or checks fail, attempts < 3
   - Sets `approval_status: "rejected"`
   - Provides specific feedback per dimension (hook, storytelling, voice, mechanics)
   - Increments `revision_count`
   - Routes back to Writer node with editor feedback
   - Writer uses `revision.txt` prompt with targeted guidance for each low-scoring dimension

3. **⚠️ FORCE PUBLISH**: Checks fail, revisions exhausted (≥ 3 attempts)
   - Sets `approval_status: "force_publish"`
   - Prepends editor's note with all scores and unresolved issues
   - Routes to Publisher node with forced note (or ends the run if auto-publish is off)
   - Marks article with warning in logs

### 8. Publisher Node
- Runs automatically after editor approval when auto-publish to Ghost is on; otherwise invoked on demand from the UI or MCP `publish_blog`
- Checks for forced publish note and prepends if present
- Saves article to local `output/` directory with timestamp
- Removes H1 title from content (sent separately to avoid duplication)
- Publishes to Ghost CMS with complete metadata:
  - Title (SEO-optimized)
  - Content (formatted, with forced publish note if applicable)
  - Meta description
  - **Excerpt** (for listing pages)
  - Tags
- Publishes as draft or published based on `PUBLISH_AS_DRAFT` setting
- Returns post ID and URL
- Logs warnings if article was force-published

## Social Media Notification System

When a blog post is published to Ghost CMS, an automated notification system sends you an email with AI-generated social media post proposals:

- **LinkedIn post** — Professional tone, optimized for engagement (<3000 chars)
- **Bluesky post** — Conversational tone, concise format (<300 chars)

### How It Works

```
Blog Published → Ghost CMS → Ghost Webhook → Next.js API Route → Email
                                                      ↓
                                             Anthropic API
                                           (generates posts)
```

The webhook is handled by the Next.js app at `/api/webhook/ghost`. Ghost calls this endpoint whenever a post is published, the route generates social copy using Claude, and delivers it via Mailgun.

### Setup

Requires:
1. Mailgun account (free tier: 5,000 emails/month)
2. Ghost CMS webhook pointing to your deployed web URL: `https://your-web-url.com/api/webhook/ghost`

Add to your web environment:
```env
MAILGUN_API_KEY=your_mailgun_api_key
MAILGUN_DOMAIN=your_mailgun_domain
EMAIL_FROM=noreply@yourdomain.com
EMAIL_TO=you@youremail.com
OPENROUTER_API_KEY=your_openrouter_api_key
```

## Running Tests

```bash
# Run all tests
pytest

# Run specific test file
pytest tests/test_tools.py

# Run with coverage
pytest --cov=. --cov-report=html

# Run with verbose output
pytest -v
```

## Configuration Options

All settings can be customized in `.env`:

| Variable | Default | Description |
|----------|---------|-------------|
| `WORD_COUNT_TARGET` | 3500 | Target word count for articles |
| `NUM_SECTIONS` | 4 | Number of main content sections |
| `BLOG_TONE` | informative and insightful | Writing tone and style |
| `MIN_INLINE_LINKS` | 10 | Minimum inline citations required |
| `TARGET_KEYWORD_DENSITY` | 1.5 | Target keyword density (%) |
| `PUBLISH_AS_DRAFT` | true | Publish as draft or published |
| `OUTPUT_DIR` | output | Local output directory |

## LangSmith Tracing (Optional)

LangSmith provides powerful tracing and debugging capabilities for your LangGraph workflows. The system uses the official `langchain-openrouter` package so LangSmith correctly identifies the provider and model name (e.g. `anthropic/claude-sonnet-5.5`) instead of labelling all runs as OpenAI. With LangSmith, you can:

- 📊 **Visualize the entire workflow** - See each node execution in a timeline
- 🔍 **Inspect LLM calls** - View prompts, responses, and token usage
- ⏱️ **Track performance** - Monitor execution time for each node
- 💰 **Monitor costs** - Track API usage across runs
- 🐛 **Debug issues** - Replay runs and identify bottlenecks
- 📈 **Analytics** - Aggregate metrics across multiple runs

### Setup LangSmith

1. **Create a LangSmith account** at [smith.langchain.com](https://smith.langchain.com)

2. **Get your API key** from the LangSmith dashboard

3. **Add to your `.env` file:**
```env
# Enable LangSmith tracing
LANGCHAIN_TRACING_V2=true

# Your LangSmith API key
LANGCHAIN_API_KEY=your_langsmith_api_key_here

# Optional: Custom project name (defaults to "blog-generation")
LANGCHAIN_PROJECT=my-blog-project
```

4. **Run the system** - Tracing is now automatic!

```bash
python main.py "Your topic"
```

5. **View traces** at [smith.langchain.com](https://smith.langchain.com)

### What You'll See in LangSmith

Each blog generation run will show:

- **Research Node**: All web searches, sources gathered, headline candidates generated
- **Audience Analysis Node**: Target reader persona and pain point identification
- **Writer Node**: LLM prompt and full article generation (with audience context and headlines)
- **Fact Checker Node**: Web searches for claim verification and LLM fact assessment
- **SEO Node**: SEO analysis, optimization, and excerpt generation
- **Formatter Node**: Content formatting transformations and visual recommendations
- **Editor Node**: Editorial scoring (cohesiveness, hook, storytelling, voice) and quality validation
- **Publisher Node**: Ghost CMS API calls

### Example Trace View

```
Blog Generation Run (4m 30s)
├── research_node (45s)
│   ├── BraveSearchTool: "AI trends" (3s)
│   ├── BraveSearchTool: "machine learning 2026" (2s)
│   └── LLM Call: Research summary + headlines (40s)
├── audience_analysis_node (20s)
│   └── LLM Call: Audience persona + pain points (20s)
├── writer_node (2m 15s)
│   └── LLM Call: Generate 3500 word article (2m 15s)
├── fact_checker_node (30s)
│   ├── BraveSearchTool: Verify claim 1 (5s)
│   ├── BraveSearchTool: Verify claim 2 (5s)
│   └── LLM Call: Fact check assessment (20s)
├── formatter_node (5s)
│   └── LLM Call: Format for Ghost CMS + visual suggestions (5s)
├── seo_node (20s)
│   └── LLM Call: SEO optimization + excerpt generation (20s)
├── editor_node (15s)
│   └── LLM Call: Score cohesiveness, hook, storytelling, voice (15s)
└── publisher_node (7s)
    └── GhostCMSTool: Publish with excerpt to CMS (7s)
```

### Disable LangSmith

To disable tracing, set in `.env`:
```env
LANGCHAIN_TRACING_V2=false
```

Or simply remove/comment out the LangSmith variables.

## Troubleshooting

### Configuration Errors

If you see configuration validation errors:
```
Configuration validation failed:
  - OPENROUTER_API_KEY is required
```

Ensure your `.env` file has `OPENROUTER_API_KEY` configured.

### API Rate Limits

- **Brave Search**: Free tier allows 2,000 queries/month
- **Anthropic**: Check your plan's rate limits
- **Ghost CMS**: Typically no rate limits for Admin API

### Quality Score Low

If quality scores are consistently low:
- Check that the LLM is generating full 3,500+ word articles
- Verify inline links are being included
- Ensure proper heading structure (1 H1, 4+ H2s)

## Cost Estimates

**Per blog post:**
- OpenRouter (Claude Sonnet): ~$0.15-0.30
- Brave Search: Free (within limits)
- Ghost CMS: Varies by hosting

## Comparison to CrewAI Version

This LangGraph implementation provides:
- ✅ More explicit state management
- ✅ Better debugging and observability (LangSmith tracing)
- ✅ Simpler, more Pythonic code
- ✅ Easier to extend and customize
- ✅ Direct LangChain integration
- ✅ No CrewAI dependency overhead
- ✅ Built-in LangSmith support for monitoring and debugging

## Contributing

Contributions welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Submit a pull request

## License

MIT License - feel free to use this project however you like!

## Acknowledgments

- Inspired by the [Blogging-with-CrewAI](https://github.com/christancho/Blogging-with-CrewAI) project
- Built with [LangChain](https://github.com/langchain-ai/langchain) and [LangGraph](https://github.com/langchain-ai/langgraph)
- Powered by [Anthropic Claude](https://www.anthropic.com/)

## Support

For issues or questions:
- Open an issue on GitHub
- Check the troubleshooting section above
- Review the example `.env` configuration

---

**Built with ❤️ using LangGraph and Claude**
