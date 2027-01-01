"""Executable checks for rules previously kept only in agent docs.

1. Every relative Markdown link in AGENTS.md resolves to a tracked/existing path.
2. cluster/orchestrator/orchestrator.env.example uses plain KEY=value lines with
   no shell ${...} expansion (`load_conf` in watchdog.py; DEV_ENVIRONMENT.md).
3. Subagent definitions in .claude/agents/ referenced by docs/MODEL_ROUTING.md
   exist and include the required `## Reasoning` report contract.
4. `checks/check_docs.py` enforces Future home placement below `# Title`,
   relative link/anchor resolution, and generated-only local images.
"""
import os
import re
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'checks'))
import check_docs  # noqa: E402

LINK_RE = re.compile(r'(?<!!)\[[^\]]*\]\(([^)]+)\)')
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
        math, hard = 'docs/helpers/math.md', 'docs/helpers/hard-work.md'
        for name, briefs in (('fable', [math]), ('opus', [hard]), ('opus-5-5', [math, hard])):
            path = os.path.join(REPO, '.claude', 'agents', f'{name}.md')
            self.assertTrue(os.path.isfile(path), f'Missing agent definition: {path}')
            with open(path, encoding='utf-8') as f:
                body = f.read()
            self.assertIn('## Reasoning', body, f'{path} is missing the ## Reasoning report contract')
            for brief in briefs:
                self.assertIn(brief, body, f'{path} does not point to {brief}')
                with open(os.path.join(REPO, brief), encoding='utf-8') as f:
                    self.assertIn('## Reasoning', f.read(), f'{brief} is missing the ## Reasoning report contract')

    def test_check_docs_future_home_and_images(self):
        self.assertTrue(check_docs.future_home_warnings('Future home: `pisot-lab`\n\n# Title\n'))
        self.assertEqual(check_docs.future_home_warnings('# Title\n\n*Future home: `pisot-lab`*\n'), [])
        for img, gen in check_docs.GENERATED_IMAGES.items():
            self.assertTrue(os.path.isfile(os.path.join(REPO, gen)), f'Missing generator {gen} for {img}')
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'doc.md')
            warns = check_docs.link_and_image_warnings(p, '[bad](nope.md)\n![shot](fake.png)\n')
            self.assertEqual(len(warns), 2)


if __name__ == '__main__':
    unittest.main()
