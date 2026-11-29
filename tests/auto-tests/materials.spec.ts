import { apiEndpointMatches, loginThroughForm } from './navigation';
import { expect, test } from '@playwright/test';

const courseId = 'e1863725-5393-4304-a48d-a32efdd378c0';
const title = 'Курс для проверки материалов';

test.beforeEach(async ({ page }) => {
  await loginThroughForm(page);
  await page.route(apiEndpointMatches('courses'), route => route.fulfill({ json: {
    content: [{ courseId, title }], totalElements: 1, totalPages: 1, last: true,
  } }));
  await page.route(apiEndpointMatches('materials'), route => route.fulfill({ json: {
    content: [], totalElements: 0, totalPages: 0, number: 0, first: true, last: true,
  } }));
  await page.getByRole('link',{name:'Материалы',exact:true}).click();
});

test('Без выбранного курса загрузка недоступна, список пуст', async ({ page }) => {
  await expect(page.getByText('Материалов пока нет', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Выберите файлы' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Удалить', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: /Все курсы/ }).click();
  await page.getByRole('option', { name: title }).click();
  await expect(page.getByRole('button', { name: 'Выберите файлы' })).toBeEnabled();
});

test('Очередь принимает PDF, показывает ошибки файлов и позволяет отменить выбор', async ({ page }) => {
  await page.getByRole('button', { name: /Все курсы/ }).click();
  await page.getByRole('option', { name: title }).click();
  await page.locator('input[type=file]').setInputFiles([
    { name: 'notes.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') },
    { name: 'empty.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(0) },
    { name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('notes') },
  ]);
  await expect(page.getByText(/empty\.pdf — пустой файл/)).toBeVisible();
  await expect(page.getByText(/notes\.txt — только PDF или DOCX/)).toBeVisible();
  const submit = page.getByRole('button', { name: 'Загрузить', exact: true });
  await expect(submit).toBeEnabled();
  await page.getByRole('button', { name: 'Убрать notes.pdf' }).click();
  await expect(submit).toHaveCount(0);
});
