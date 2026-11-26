import { describe, expect, it } from 'vitest';
import { decodeErrorPayload } from './index';

describe('decodeErrorPayload', () => {
  it('turns a failed blob download back into the server refusal', async () => {
    const payload = new Blob([JSON.stringify({
      detail: '本体 7 当前为 draft，仅已发布本体可生成代码。',
      code: 'codegen_requires_published',
      facts: { ontologyId: '7', status: 'draft' },
    })], { type: 'application/json' });
    expect(await decodeErrorPayload(payload)).toEqual({
      detail: '本体 7 当前为 draft，仅已发布本体可生成代码。',
      code: 'codegen_requires_published',
      facts: { ontologyId: '7', status: 'draft' },
    });
  });

  it('does not turn a gateway page or a plain object into a fabricated refusal', async () => {
    expect(await decodeErrorPayload(new Blob(['<html>Bad gateway</html>']))).toBeUndefined();
    const payload = { detail: 'Already decoded' };
    expect(await decodeErrorPayload(payload)).toBe(payload);
    expect(await decodeErrorPayload(undefined)).toBeUndefined();
  });
});
