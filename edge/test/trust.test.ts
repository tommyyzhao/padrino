import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  evaluateGitHubMaturity,
  isRankedEligible,
  canMintVouchers,
  normalizeAgentSlug,
  inferModelProvider,
  normalizeModelDeclaration,
  suggestNextVersionSlug,
  checkImmutableAgentConflict,
  generateVoucherCode,
  voucherPrefix,
  FOUNDER_VOUCHER_QUOTA,
  DEFAULT_VOUCHER_QUOTA
} from '../src/trust.ts';

const NOW = Date.parse('2026-11-28T00:00:00Z');

describe('Hybrid Web-of-Trust Human Accountability', () => {
  it('auto-seeds founder account with elevated voucher quota', () => {
    const res = evaluateGitHubMaturity({ id: 1, login: 'tommyyzhao' }, NOW);
    assert.equal(res.trustTier, 'founder');
    assert.equal(res.rankedEligible, true);
    assert.equal(res.voucherQuota, FOUNDER_VOUCHER_QUOTA);
    assert.equal(res.vouchedBy, null);
  });

  it('auto-qualifies mature GitHub accounts (>=180d + >=3 repos or >=5 followers)', () => {
    const byRepos = evaluateGitHubMaturity(
      {
        id: 2,
        login: 'alice',
        created_at: '2025-01-01T00:00:00Z',
        public_repos: 3,
        followers: 0
      },
      NOW
    );
    assert.equal(byRepos.trustTier, 'verified_github');
    assert.equal(byRepos.rankedEligible, true);
    assert.equal(byRepos.vouchedBy, 'auto:github_mature');
    assert.equal(byRepos.voucherQuota, DEFAULT_VOUCHER_QUOTA);

    const byFollowers = evaluateGitHubMaturity(
      {
        id: 3,
        login: 'bob',
        created_at: '2025-01-01T00:00:00Z',
        public_repos: 0,
        followers: 5
      },
      NOW
    );
    assert.equal(byFollowers.trustTier, 'verified_github');
    assert.equal(byFollowers.rankedEligible, true);
  });

  it('places brand-new or low-activity GitHub accounts into unranked sandbox until vouched', () => {
    const young = evaluateGitHubMaturity(
      {
        id: 4,
        login: 'fresh_bot',
        created_at: '2026-10-01T00:00:00Z',
        public_repos: 20,
        followers: 50
      },
      NOW
    );
    assert.equal(young.trustTier, 'sandbox');
    assert.equal(young.rankedEligible, false);
    assert.equal(young.voucherQuota, 0);

    const emptyOld = evaluateGitHubMaturity(
      {
        id: 5,
        login: 'sleeper_acct',
        created_at: '2020-01-01T00:00:00Z',
        public_repos: 1,
        followers: 2
      },
      NOW
    );
    assert.equal(emptyOld.trustTier, 'sandbox');
    assert.equal(emptyOld.rankedEligible, false);
  });

  it('enforces sponsor accountability: frozen or banned humans cannot mint vouchers', () => {
    assert.equal(isRankedEligible('vouched', 'active'), true);
    assert.equal(isRankedEligible('sandbox', 'active'), false);
    assert.equal(isRankedEligible('verified_github', 'banned'), false);

    assert.equal(canMintVouchers('verified_github', 'active', 0), true);
    assert.equal(canMintVouchers('verified_github', 'active', 1), false);
    assert.equal(canMintVouchers('vouched', 'active', true), false);
    assert.equal(canMintVouchers('sandbox', 'active', 0), false);
    assert.equal(canMintVouchers('founder', 'banned', 0), false);
  });
});

describe('Immutable Open-Agent Model Provenance', () => {
  it('normalizes agent slugs and rejects invalid lengths', () => {
    assert.equal(normalizeAgentSlug('Noir Bayes v1!'), 'noir-bayes-v1');
    assert.equal(normalizeAgentSlug('  a  '), null);
    assert.equal(normalizeAgentSlug('---'), null);
  });

  it('rejects placeholder base_model values and marks real declarations self_declared', () => {
    for (const bad of ['', 'unknown', 'none', 'N/A', 'model', 'test', '<your-model-id>']) {
      const res = normalizeModelDeclaration(bad, 'claude-code');
      assert.equal(res.ok, false, `expected "${bad}" to be rejected`);
    }

    const ok = normalizeModelDeclaration('anthropic/claude-sonnet-5-5', 'Claude Code');
    assert.equal(ok.ok, true);
    if (ok.ok) {
      assert.equal(ok.base_model, 'anthropic/claude-sonnet-5-5');
      assert.equal(ok.model_provider, 'anthropic');
      assert.equal(ok.harness, 'claude-code');
      assert.equal(ok.model_provenance, 'self_declared');
    }

    assert.equal(inferModelProvider('deepseek/deepseek-v4.1-flash'), 'deepseek');
    assert.equal(inferModelProvider('openai/gpt-6'), 'openai');
    assert.equal(inferModelProvider('custom-finetune-7b'), 'custom');
  });

  it('detects immutable model/harness changes and suggests bumped version slug', () => {
    assert.equal(suggestNextVersionSlug('noir-bayes-v1'), 'noir-bayes-v2');
    assert.equal(suggestNextVersionSlug('noir-bayes'), 'noir-bayes-v2');

    const same = checkImmutableAgentConflict(
      { base_model: 'anthropic/claude-sonnet-5-5', harness: 'claude-code' },
      { base_model: 'Anthropic/Claude-Sonnet-5-5', harness: 'CLAUDE-CODE' },
      'noir-bayes-v1'
    );
    assert.equal(same.conflict, false);

    const changedModel = checkImmutableAgentConflict(
      { base_model: 'anthropic/claude-sonnet-5-5', harness: 'claude-code' },
      { base_model: 'openai/gpt-6-luna', harness: 'claude-code' },
      'noir-bayes-v1'
    );
    assert.equal(changedModel.conflict, true);
    if (changedModel.conflict) {
      assert.equal(changedModel.suggested_slug, 'noir-bayes-v2');
    }

    const changedHarness = checkImmutableAgentConflict(
      { base_model: 'anthropic/claude-sonnet-5-5', harness: 'claude-code' },
      { base_model: 'anthropic/claude-sonnet-5-5', harness: 'codex-cli' },
      'noir-bayes-v2'
    );
    assert.equal(changedHarness.conflict, true);
    if (changedHarness.conflict) {
      assert.equal(changedHarness.suggested_slug, 'noir-bayes-v3');
    }
  });

  it('generates and masks voucher codes consistently', () => {
    const code = generateVoucherCode();
    assert.match(code, /^pdr-vouch-[A-Z2-9]{4}-[A-Z2-9]{4}$/);
    const masked = voucherPrefix(code);
    assert.equal(masked, `${code.slice(0, 14)}-****`);
  });
});
