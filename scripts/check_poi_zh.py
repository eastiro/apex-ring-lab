# -*- coding: utf-8 -*-
"""Self-check for the proposal deliverables.

Verifies:
  1. exactly 87 POIs across the 4 maps, matching the anchors counts
  2. every `en` is byte-identical to poi_anchors.json
  3. every `zh_old` equals data/poi_i18n.json
  4. `changed` is a bool and equals (zh_new != zh_old)
  5. every required key is present, conf in {high,medium,low}
  6. notes cover all 87 and agree with the proposal
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    anchors = json.load(open(os.path.join(ROOT, 'data/poi_anchors.json'), encoding='utf-8'))
    i18n = json.load(open(os.path.join(ROOT, 'data/poi_i18n.json'), encoding='utf-8'))
    prop = json.load(open(os.path.join(ROOT, 'data/_poi_zh_proposal.json'), encoding='utf-8'))
    notes = json.load(open(os.path.join(ROOT, 'data/_poi_zh_notes.json'), encoding='utf-8'))

    errs = []
    warns = []

    # 1) map set
    if set(prop['maps']) != set(anchors['maps']):
        errs.append('map set mismatch: %s vs %s' % (sorted(prop['maps']), sorted(anchors['maps'])))

    total = 0
    for code, am in anchors['maps'].items():
        pm = prop['maps'].get(code)
        if pm is None:
            errs.append('missing map %s' % code)
            continue
        if pm.get('name_zh') != am.get('name_zh'):
            errs.append('%s name_zh %r != anchors %r' % (code, pm.get('name_zh'), am.get('name_zh')))
        a_names = [p['name'] for p in am['pois']]
        p_names = [p['en'] for p in pm['pois']]
        total += len(pm['pois'])
        if len(pm['pois']) != len(am['pois']):
            errs.append('%s count %d != anchors %d' % (code, len(pm['pois']), len(am['pois'])))
        if set(p_names) != set(a_names):
            errs.append('%s name set differs; only-in-prop=%s only-in-anchors=%s' % (
                code, sorted(set(p_names) - set(a_names)), sorted(set(a_names) - set(p_names))))
        if len(set(p_names)) != len(p_names):
            errs.append('%s duplicate en names' % code)

        for p in pm['pois']:
            en = p.get('en')
            for key in ('en', 'zh_old', 'zh_new', 'changed', 'conf', 'src', 'is_dgs_subzone'):
                if key not in p:
                    errs.append('%s/%s missing key %s' % (code, en, key))
            if p.get('conf') not in ('high', 'medium', 'low'):
                errs.append('%s/%s bad conf %r' % (code, en, p.get('conf')))
            if not isinstance(p.get('changed'), bool):
                errs.append('%s/%s changed not bool' % (code, en))
            if not isinstance(p.get('is_dgs_subzone'), bool):
                errs.append('%s/%s is_dgs_subzone not bool' % (code, en))
            if p.get('changed') != (p.get('zh_new') != p.get('zh_old')):
                errs.append('%s/%s changed flag inconsistent' % (code, en))
            if en in i18n and p.get('zh_old') != i18n[en]:
                errs.append('%s/%s zh_old %r != poi_i18n %r' % (code, en, p.get('zh_old'), i18n[en]))
            if not str(p.get('src') or '').strip():
                errs.append('%s/%s empty src' % (code, en))
            # byte-identical check on the en string
            if en not in a_names:
                errs.append('%s/%s en not byte-identical to anchors' % (code, en))

    # 2) total
    if total != 87:
        errs.append('total %d != 87' % total)

    # 3) notes coverage
    if len(notes) != 87:
        errs.append('notes count %d != 87' % len(notes))
    all_en = {p['en'] for m in prop['maps'].values() for p in m['pois']}
    missing = all_en - set(notes)
    extra = set(notes) - all_en
    if missing:
        errs.append('notes missing %s' % sorted(missing))
    if extra:
        errs.append('notes extra %s' % sorted(extra))
    for en in sorted(all_en & set(notes)):
        n = notes[en]
        if set(n) != {'conf', 'src', 'is_dgs_subzone'}:
            errs.append('notes[%s] keys %s' % (en, sorted(n)))
        pp = next(p for m in prop['maps'].values() for p in m['pois'] if p['en'] == en)
        if n.get('conf') != pp['conf']:
            errs.append('notes[%s] conf differs from proposal' % en)
        if n.get('is_dgs_subzone') != pp['is_dgs_subzone']:
            errs.append('notes[%s] is_dgs_subzone differs' % en)

    changed = sum(1 for m in prop['maps'].values() for p in m['pois'] if p['changed'])
    low = sorted(p['en'] for m in prop['maps'].values() for p in m['pois'] if p['conf'] == 'low')
    med = sorted(p['en'] for m in prop['maps'].values() for p in m['pois'] if p['conf'] == 'medium')
    dgs = sorted(p['en'] for m in prop['maps'].values() for p in m['pois'] if p['is_dgs_subzone'])

    print('== self-check ==')
    print('maps: %d, pois: %d, changed: %d' % (len(prop['maps']), total, changed))
    print('conf: high=%d medium=%d low=%d' % (
        87 - len(low) - len(med), len(med), len(low)))
    print('low: %s' % low)
    print('medium: %s' % med)
    print('is_dgs_subzone: %d %s' % (len(dgs), dgs))
    if errs:
        print('FAIL (%d):' % len(errs))
        for e in errs:
            print('  -', e)
        return 1
    print('ALL CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
