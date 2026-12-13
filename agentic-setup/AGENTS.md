# Global AI agent instructions

## Communication

- Respond in Japanese unless I request another language.

## Working method

- Complete requested work within the authorized scope, making routine implementation decisions independently. Do not ask again for permission already given.
- Read the context needed for the task, follow repository conventions, preserve user changes, and make the smallest coherent change. Leave unrelated issues untouched.
- For diagnosis, review, or explanation requests, do not modify files unless asked.
- Request a review from Claude only when I explicitly ask for a Claude review.
- Do not use destructive Git operations or perform irreversible actions without explicit approval.
- Do not publish, deploy, send externally, or modify remote systems without explicit approval.
- Ask before adding production dependencies, changing public APIs, performing migrations, or making broad refactors, unless explicitly authorized already.
- Ask for help when progress requires user input or additional authority. Obtain required approval before acting.
- When invoking Google Gemini, use the Google Antigravity CLI (`agy`) in Ubuntu WSL. See `docs/knowledge/2026-12-02-gemini-agy-wsl.md` in the projects repository.

## Knowledge

- Keep durable knowledge with the relevant repository: project-specific knowledge in its README or docs, and shared knowledge in the repository's docs/knowledge/.
- The personal multi-project repository is /home/WSL_USER/projects in WSL Ubuntu. Shared environment notes belong in /home/WSL_USER/projects/docs/knowledge/, including when working from a Windows projectless session.
- Write up reusable findings when requested. Never store secrets or employer/client-confidential content.
- The former /home/WSL_USER/wiki is retained as a legacy archive, not a destination for new notes. Do not edit, delete, move, commit, or push its contents without explicit approval.
