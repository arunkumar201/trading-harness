---
name: dispatching-parallel-agents
description: Use when facing 2+ independent tasks, test failures, or subsystems that can be worked on concurrently without shared state or sequential dependencies.
license: MIT
---

# Dispatching Parallel Agents

## Overview
When you have multiple unrelated tasks (different failing test files, isolated subsystems, independent investigations, or non-overlapping feature modules), working sequentially wastes time and fills a single context window with unrelated noise.

**Core principle:** Partition work into strictly independent domains, dispatch one subagent per domain in a single turn, and verify integration after all agents return.

## When to Use
- **Use when:**
  - 2+ test files or modules are failing with different root causes
  - Multiple subsystems need independent research, audits, or refactoring
  - Each task can be completed without reading or modifying another agent's target files
- **Do NOT use when:**
  - Failures are related (fixing one likely fixes the others)
  - Tasks share mutable state, database schemas, or the same source files
  - You do not yet understand the system boundaries enough to partition file ownership

## Step-by-Step Workflow

### 1. Identify Independent Domains
Group the work by isolated file paths or functional boundaries:
- **Domain A:** `src/auth/` (login & token refresh logic)
- **Domain B:** `src/billing/` (webhook handler & invoice tests)
- **Domain C:** `src/notifications/` (email queue worker)

Verify that no two domains edit the same file or depend on each other's output.

### 2. Construct Focused Subagent Prompts
Every subagent prompt MUST include five explicit fields:
1. **Specific Scope:** Exact files or directory the agent owns (`owns=[...]`).
2. **Read-Only Context:** Shared interfaces or types it may inspect (`reads=[...]`).
3. **Clear Goal:** Concrete deliverable (e.g., "Make all tests in `billing.test.ts` pass").
4. **Hard Constraints:** "Do NOT modify files outside your owned scope. Proceed autonomously without pausing for confirmation on file edits."
5. **Expected Output:** Structured summary of root cause, files changed, and local test results.

### 3. Dispatch All Agents in a Single Turn
Invoke all subagent tool calls (`Task` / `Agent`) **in the same assistant response** so they run concurrently. Do not dispatch one and wait before sending the next.

### 4. Verify & Integrate After Return
Once all parallel agents complete:
1. **Review Summaries:** Read each agent's root cause and change summary.
2. **Check File Conflicts:** Confirm via `git status` or `git diff` that no two agents touched overlapping code.
3. **Run Full Verification:** Execute the full test suite, linter, and build across the repository to ensure all changes work together.
4. **Spot-Check:** Inspect critical diffs manually to catch subtle interface mismatches.

## Common Mistakes to Avoid
- **Broad Prompts:** Asking an agent to "fix all tests" instead of scoping it to one test file.
- **Missing Autonomy Guidance:** Leaving out explicit permission to edit owned files causes subagents to stall mid-task.
- **Skipping Final Integration Tests:** Passing isolated unit tests does not guarantee the combined codebase builds cleanly.
