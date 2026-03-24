# Local Environment Constraints (Phanes)

## Overview

Phanes is currently running on a local Windows laptop using Ollama as the LLM backend.

## Key Constraints

### Hardware Limitations

- Limited RAM and storage
- Large models may fail to load
- Embedding models must be lightweight

### Storage Constraints

- Ollama models can take several GB
- Vectorstore also grows over time

### Performance Constraints

- Multi-agent orchestration is slow locally
- Multiple agent calls increase latency significantly

## Model Choices

### Embedding Model

- Using: `nomic-embed-text`
- Reason: lightweight and stable locally

### Generation Model

- Using local Ollama models (e.g. llama3)
- Tradeoff: slower but offline

## Practical Adjustments

- Use smaller embedding models
- Limit number of tasks during testing
- Use fast mode for local development
- Avoid large dataset ingestion at once

## Windows-Specific Notes

- Avoid Linux-specific tools
- Prefer PowerShell-based solutions
- Use local file system paths

## Conclusion

The system is designed for scalability, but local testing requires optimization.  
Fast mode and lightweight models are essential for development on a laptop.
