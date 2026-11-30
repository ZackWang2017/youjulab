import { describe, expect, it } from 'vitest';
import { assetLink, linkedAsset, referenceQuery } from './asset-links';

describe('mindmap asset references', () => {
  it('detects the trigger at the caret without consuming trailing text', () => {
    expect(referenceQuery('说明 #/ 后续', 5)).toEqual({ start: 3, end: 5, query: '/' });
    expect(referenceQuery('普通节点', 4)).toBeNull();
    expect(referenceQuery('#/项目\n正文', 8)).toBeNull();
  });

  it('preserves spaces and hierarchical queries and chooses the latest trigger', () => {
    const text = '前文 #/旧项目 #/腾讯控股（00700.hk）/pdf/财报';
    expect(referenceQuery(text, text.length)?.query).toBe('/腾讯控股（00700.hk）/pdf/财报');
  });

  it('roundtrips stable IDs and ignores normal external hyperlinks', () => {
    const id = 'asset /中文#';
    expect(linkedAsset(assetLink(id))).toBe(id);
    expect(linkedAsset('https://example.com')).toBeNull();
    expect(linkedAsset('#/asset/')).toBeNull();
    expect(linkedAsset('#/asset/%xx')).toBeNull();
  });
});
