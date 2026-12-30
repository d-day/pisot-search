"""Executable checks for rules previously kept only in agent docs.

1. Every relative Markdown link in AGENTS.md resolves to a tracked/existing path.
2. cluster/orchestrator/orchestrator.env.example uses plain KEY=value lines with
   no shell ${...} expansion (load_conf in watchdog.py does not expand them;
   DEV_ENVIRONMENT.md).
3. Subagent definitions in .claude/agents/ referenced by docs/MODEL_ROUTING.md
   exist and include the required `## Reasoning` report contract.
"""
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINK_RE = re.compile(r'\[[^\]]*\]\(([^)]+)\)')
SHELL_EXP_RE = re.compile(r'\$\{[^}]+\}')


class TestAgentDocsContracts(unittest.TestCase):
    def test_agents_md_links_resolve(self):
        agents_path = os.path.join(REPO, 'AGENTS.md')
        with open(agents_path, encoding='utf-8') as f:
            text = f.read()
        missing = []
        for target in LINK_RE.findall(text):
            target = target.strip()
            if target.startswith(('http://', 'https://', '#', 'mailto:')):
                continue
            rel = target.split('#', 1)[0]
            if not rel:
                continue
            full = os.path.normpath(os.path.join(REPO, rel))
            if not os.path.exists(full):
                missing.append(target)
        self.assertEqual(missing, [], f'Broken relative links in AGENTS.md: {missing}')

    def test_orchestrator_env_example_has_no_shell_expansion(self):
        path = os.path.join(REPO, 'cluster', 'orchestrator', 'orchestrator.env.example')
        self.assertTrue(os.path.isfile(path), 'Missing cluster/orchestrator/orchestrator.env.example')
        bad = []
        with open(path, encoding='utf-8') as f:
            for i, line in enumerate(f, 1):
                s = line.strip()
                if not s or s.startswith('#'):
                    continue
                if SHELL_EXP_RE.search(s):
                    bad.append((i, s))
        self.assertEqual(
            bad, [],
            f'orchestrator.env.example contains shell ${{...}} expansion (watchdog load_conf reads plain KEY=value): {bad}',
        )

    def test_model_routing_claude_agents_carry_reasoning_contract(self):
        for name in ('hard-opus', 'hard-opus-5-5', 'math-fable'):
            path = os.path.join(REPO, '.claude', 'agents', f'{name}.md')
            self.assertTrue(os.path.isfile(path), f'Missing agent definition: {path}')
            with open(path, encoding='utf-8') as f:
                body = f.read()
            self.assertIn('## Reasoning', body, f'{path} is missing the ## Reasoning report contract')


if __name__ == '__main__':
    unittest.main()
