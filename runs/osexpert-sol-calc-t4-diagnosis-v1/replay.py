"""Replay the recorded v7.1 Calc T4 desktop actions and separate the two scores."""
import json
from pathlib import Path
import shutil

from PIL import Image, ImageChops

from desktop_env.desktop_env import DesktopEnv
from desktop_env.evaluators.metrics.table import compare_table
from examples.desktop_eval import evaluate_components
from examples.desktop_sol_pilot import sha
from examples.osworld import validate_command, wait_for_desktop


HERE = Path(__file__).resolve().parent
RUNS = HERE.parent
RUN = RUNS / 'osexpert-sol-v7_1-pilot-v1'
NATIVE = Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
TASK = 'libreoffice_calc/libreoffice_calc_T4'
CASE = RUN / 'cases' / TASK
REGIONS = {
    17: (110, 305, 522, 409),
    18: (110, 305, 1253, 450),
    19: (110, 305, 1253, 450),
}


def main():
    output = HERE / 'replay'
    output.mkdir()
    task = json.loads((CASE / 'task.json').read_text())
    summary = json.loads((RUN / 'summary.json').read_text())
    runtime = json.loads((RUNS / 'osexpert-sol-v7_1-pilot-analysis-v1/runtime_environment.json').read_text())
    for name, checksum in runtime['native_sources_sha256'].items():
        assert sha(NATIVE / name) == checksum, name
    cache = output / 'cache' / task['id']
    cache.mkdir(parents=True)
    for asset in summary['input_assets']:
        if asset['task'] == TASK:
            source = RUN / 'cache' / task['id'] / asset['cache_name']
            assert sha(source) == asset['sha256'], source
            shutil.copyfile(source, cache / source.name)
    actions = [json.loads(line) for line in (CASE / 'actions.jsonl').read_text().splitlines()]
    assert actions[-1]['command'] == 'FAIL'
    env = DesktopEnv(provider_name='docker', path_to_vm=str(NATIVE / 'docker_vm_data/Ubuntu.qcow2'),
                     action_space='pyautogui', headless=True, require_a11y_tree=False,
                     cache_dir=str(output / 'cache'), client_password='password')
    try:
        initial = wait_for_desktop(env, env.reset(task_config=task))
        (output / '0000.png').write_bytes(initial['screenshot'])
        frame_checks = {}
        for action in actions:
            command = action['command']
            validate_command(command)
            observation, _, done, _ = env.step(command, pause=2)
            step = action['step']
            assert done == (command == 'FAIL')
            file = output / f'{step:04d}.png'
            file.write_bytes(observation['screenshot'])
            if step in REGIONS:
                region = REGIONS[step]
                original = Image.open(CASE / file.name).convert('RGB').crop(region)
                replayed = Image.open(file).convert('RGB').crop(region)
                frame_checks[step] = {'region': region,
                                      'identical_rgb': ImageChops.difference(original, replayed).getbbox() is None}
            print(f'Replayed {step}/{len(actions)}', flush=True)
        for name in ('native_exit', 'artifact_only'):
            (output / name).mkdir()
        exit_score = evaluate_components(env, output / 'native_exit', strict_errors=True)
        terminal = env.action_history.pop()
        assert terminal == 'FAIL'
        try:
            artifact_score = evaluate_components(env, output / 'artifact_only', strict_errors=True)
        finally:
            env.action_history.append(terminal)
        evaluator = task['evaluator']
        actual = cache / evaluator['result']['dest']
        expected = cache / evaluator['expected']['dest']
        scores = [{'rule': rule, 'score': compare_table(str(actual), str(expected), rules=[rule])}
                  for rule in evaluator['options']['rules']]
        result = {'task': TASK, 'replayed_batches': len(actions), 'new_model_requests': 0,
                  'replay_native_score_with_FAIL': exit_score, 'replay_artifact_score': artifact_score,
                  'artifact_rule_scores': scores, 'key_frame_checks': frame_checks,
                  'artifact_path': str(actual), 'artifact_sha256': sha(actual)}
        (output / 'result.json').write_text(json.dumps(result, indent=2))
        print(json.dumps(result), flush=True)
    finally:
        env.close()


if __name__ == '__main__':
    main()
