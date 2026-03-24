# Dataset Ingestion Strategy (Phanes)

## Overview

Phanes uses a Retrieval-Augmented Generation (RAG) approach to provide agents with external knowledge. Instead of relying only on the base model, the system retrieves relevant information from a vector database.

## Why Dataset Integration Matters

Without dataset integration:

- Agents rely only on prompts and base model knowledge
- Outputs become generic and less project-specific

With dataset integration:

- Agents can use project knowledge, patterns, and past decisions
- Outputs become more accurate and consistent

## Memory Types

### Knowledge Memory

Stores external files such as:

- Documentation
- Templates
- JSON datasets
- Project notes

### Run Memory

Stores previous executions:

- Agent outputs
- Task results
- Verifier feedback

## Ingestion Process

1. Add files to `backend/knowledge/raw/`
2. Load file contents into text
3. Split text into chunks
4. Generate embeddings using an embedding model
5. Store embeddings in ChromaDB (`phanes_knowledge`)

## Retrieval Process

When an agent runs:

1. The query is embedded
2. Relevant chunks are retrieved
3. Retrieved context is injected into the prompt

## Benefits

- Improves response quality
- Makes system project-aware
- Enables learning from past runs
- Supports scalable knowledge growth
