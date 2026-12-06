import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/api/**', route => route.abort('blockedbyclient'));
  await page.goto('/tests/browser/feedback.html');
});

test('preview and transmitted payload mask personal identifiers; whole reply is absent', async ({ page }) => {
  let payload: Record<string, any> | undefined;
  await page.route('**/api/feedback', async route => {
    payload = route.request().postDataJSON();
    await route.fulfill({ json: { id: payload!.submissionId } });
  });
  await page.getByRole('button', { name: '反馈回复', exact: true }).click();
  await page.getByRole('button', { name: '有问题', exact: true }).click();
  await page.getByLabel('问题片段（可选）').fill('联系 synthetic@example.com，电话 13800138000。');
  await page.getByLabel('具体反馈', { exact: true }).fill('请隐藏 synthetic@example.com 和 13800138000');
  const preview = page.getByRole('region', { name: '实际提交预览' });
  await expect(preview).not.toContainText('synthetic@example.com');
  await expect(preview).not.toContainText('13800138000');
  await page.getByRole('button', { name: '提交反馈', exact: true }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(payload!.messageContext.rating).toBe('bad');
  expect(JSON.stringify(payload)).not.toContain('synthetic@example.com');
  expect(JSON.stringify(payload)).not.toContain('13800138000');
  expect(JSON.stringify(payload)).not.toContain('构造回复');
  await expect(page.getByRole('status').filter({ hasText: '反馈已提交' })).toBeVisible();
});

test('lost response preserves draft and retries the same submission after reopening', async ({ page }) => {
  const attempts: string[] = [];
  await page.route('**/api/feedback', async route => {
    const payload = route.request().postDataJSON();
    attempts.push(payload.submissionId);
    if (attempts.length === 1) await route.abort('failed');
    else await route.fulfill({ json: { id: payload.submissionId } });
  });
  const trigger = page.getByRole('button', { name: '反馈回复', exact: true });
  await trigger.click();
  await page.getByRole('button', { name: '有帮助', exact: true }).click();
  await page.getByLabel('具体反馈', { exact: true }).fill('步骤清楚，补充一个例子会更好');
  await page.getByRole('button', { name: '提交反馈', exact: true }).click();
  await expect(page.getByRole('alert')).toBeVisible();
  await page.getByRole('button', { name: '取消', exact: true }).click();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await expect(page.getByLabel('具体反馈', { exact: true })).toHaveValue('步骤清楚，补充一个例子会更好');
  await expect(page.getByRole('button', { name: '有帮助', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: '提交反馈', exact: true }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(attempts).toHaveLength(2);
  expect(new Set(attempts).size).toBe(1);
});

test('Escape dismisses the idle dialog and restores keyboard focus', async ({ page }) => {
  const trigger = page.getByRole('button', { name: '反馈回复', exact: true });
  await trigger.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test('associated feedback deletion is opt-in and cannot change on an unknown-result retry', async ({ page }) => {
  await page.getByRole('button', { name: '测试删除选项' }).click();
  const checkbox = page.getByRole('checkbox', { name: '同时删除我提交的关联反馈及处理记录' });
  await expect(checkbox).not.toBeChecked();
  await checkbox.check();
  await page.getByRole('button', { name: '删除', exact: true }).click();
  await expect(page.getByLabel('构造删除请求选项')).toHaveText('true');
  await expect(checkbox).toBeChecked();
  await expect(checkbox).toBeDisabled();
  await page.getByRole('button', { name: '删除', exact: true }).click();
  await expect(page.getByLabel('构造删除请求选项')).toHaveText('true');
});
