import { expect, test } from '@playwright/test';
import { apiEndpointMatches, loginThroughForm } from './navigation';

const id = '12dfd391-b48e-42fb-b7b9-1296cec5a171';
const course = {courseId:id, title:'Курс QA'};
const listing = (content: unknown[]) => ({content, totalElements:content.length, totalPages:content.length ? 1 : 0, first:true, last:true});

test.beforeEach(async ({page}) => {
  await loginThroughForm(page);
  await page.route(apiEndpointMatches('courses'), route => route.fulfill({json:listing([course])}));
  await page.route(apiEndpointMatches('courses/'+id), route => route.fulfill({json:course}));
});

test('Мои тесты: открыть первый вопрос готового теста без отправки ответов', async ({page}) => {
  const ready = {
    testId:'e2440372-f636-4aa6-b8a4-c7456c14ca91', title:'Основы SQL',
    statusTest:'CREATED', difficulty:'easy', amountQuestions:'2',
  };
  const generating = {...ready, testId:'01db023f-82f6-4fa6-acd1-965f43c6e4b1', title:'Индексы SQL', statusTest:'CREATING'};
  const questions = [
    {questionId:'0fd30320-9043-4444-b932-87bbd197287d',questionOrder:1,type:'single_choice',text:'Какой оператор читает строки таблицы?',options:['SELECT','INSERT']},
    {questionId:'e8cdab0e-cd28-4da0-a7c7-17253c9ef3d8',questionOrder:2,type:'open_answer',text:'Что такое таблица?',options:null},
  ];
  const writes: string[] = [];
  page.on('request', request => {
    if (new URL(request.url()).pathname.includes('/api/') && !['GET','OPTIONS','HEAD'].includes(request.method()))
      writes.push(request.method()+' '+new URL(request.url()).pathname);
  });
  await page.route(apiEndpointMatches('tests/'+ready.testId+'/attempts'), route => route.abort());
  await page.route(url => apiEndpointMatches('tests')(url) || apiEndpointMatches('tests/'+ready.testId)(url) || apiEndpointMatches('tests/'+ready.testId+'/questions')(url), async route => {
    if (route.request().method() !== 'GET') return route.abort();
    const url = new URL(route.request().url());
    if (apiEndpointMatches('tests')(url))
      return route.fulfill({json:listing(!url.searchParams.has('courseId') || url.searchParams.get('courseId') === id ? [ready,generating] : [])});
    if (apiEndpointMatches('tests/'+ready.testId)(url))
      return route.fulfill({json:{...ready,courseId:id}});
    if (apiEndpointMatches('tests/'+ready.testId+'/questions')(url))
      return route.fulfill({json:questions});
    return route.fallback();
  });

  await page.getByRole('link',{name:'Мои тесты',exact:true}).click();
  const pendingRow = page.locator('.table-row').filter({hasText:generating.title});
  await expect(pendingRow).toContainText('Генерируем вопросы');
  await expect(pendingRow.getByRole('button',{name:'Пройти'})).toHaveCount(0);
  const readyRow = page.locator('.table-row').filter({hasText:ready.title});
  await expect(readyRow).toContainText(course.title);
  await readyRow.getByRole('button',{name:'Пройти',exact:true}).click();
  await expect(page).toHaveURL(new RegExp('/tests/'+ready.testId+'/take$'));
  await expect(page.getByRole('heading',{name:'Вопрос 1 из 2',exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{name:questions[0].text,exact:true})).toBeVisible();
  for (const option of questions[0].options) {
    const radio = page.getByRole('radio',{name:new RegExp(option)});
    await expect(radio).toBeVisible();
    await expect(radio).not.toBeChecked();
  }
  expect(writes).toEqual([]);
});

test('Мои тесты: индикатор загрузки сменяется пустым списком', async ({page}) => {
  let release!: () => void;
  const holdResponse = new Promise<void>(resolve => { release = resolve; });
  await page.route(apiEndpointMatches('tests'), async route => {
    if (route.request().method() !== 'GET') return route.abort();
    await holdResponse;
    await route.fulfill({json:listing([])});
  });
  try {
    await page.getByRole('link',{name:'Мои тесты',exact:true}).click();
    await expect(page.getByText('Загрузка тестов…',{exact:true})).toBeVisible();
  } finally {
    release();
  }
  await expect(page.getByText('Тесты не найдены',{exact:true})).toBeVisible();
  await expect(page.locator('.table-row')).toHaveCount(0);
  await expect(page.locator('.page-error')).toHaveCount(0);
});

test('Мои тесты: при ошибке API списка появляется сообщение об ошибке', async ({page}) => {
  await page.route(apiEndpointMatches('tests'), route => route.request().method() === 'GET'
    ? route.fulfill({status:503,json:{message:'Service unavailable'}})
    : route.fallback());
  await page.getByRole('link',{name:'Мои тесты',exact:true}).click();
  await expect(page.getByText('Не удалось загрузить тесты',{exact:true})).toBeVisible();
  await expect(page.getByText('Загрузка тестов…',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Пройти',exact:true})).toHaveCount(0);
});

test('MT-LIVE — список с реального API', async ({page}) => {
  await page.route(apiEndpointMatches('courses'), route => route.continue());
  const response = page.waitForResponse(r => apiEndpointMatches('tests')(new URL(r.url())) && r.request().method()==='GET');
  await page.getByRole('link',{name:'Мои тесты',exact:true}).click();
  const r = await response;
  expect(r.status()).toBe(200);
  const data = await r.json();
  console.log('MT-LIVE totalElements='+data.totalElements+', first page='+data.content.length);
  await expect(page.getByText('Загрузка тестов…',{exact:true})).toHaveCount(0);
  await expect(page.locator('.page-error')).toHaveCount(0);
  await expect(page.locator('.table-row')).toHaveCount(data.totalElements);
  if (!data.totalElements) await expect(page.getByText('Тесты не найдены',{exact:true})).toBeVisible();
  for (const item of data.content) await expect(page.locator('.table-row .col-name').getByText(item.title,{exact:true}).first()).toBeVisible();
});

test('MT-DATA — название, курс, статусы и даты после долгой загрузки', async ({page}) => {
  const states = ['CREATED','CREATING','PASSED','ERROR'];
  const labels = ['Готов','Создаётся','Завершён','Ошибка'];
  const dates = ['2026-11-29T12:00:00Z','2026-01-05T12:00:00Z',null,'invalid-date'];
  const rows = states.map((statusTest,i)=>({testId:'test-'+i,title:'QA тест '+i,courseId:id,statusTest,createdAt:dates[i]}));
  let release!: () => void;
  const gate = new Promise<void>(resolve=>{release=resolve;});
  await page.route(apiEndpointMatches('tests'), async route=>{await gate; await route.fulfill({json:listing(rows)});});
  try {
    await page.getByRole('link',{name:'Мои тесты',exact:true}).click();
    const loading = page.getByText('Загрузка тестов…',{exact:true});
    await expect(loading).toBeVisible();
    await new Promise(resolve=>setTimeout(resolve,5000));
    await expect(loading).toBeVisible();
    await expect(page.getByText('Тесты не найдены',{exact:true})).toHaveCount(0);
  } finally { release(); }
  await expect(page.locator('.table-row')).toHaveCount(rows.length);
  for (const [i,item] of rows.entries()) {
    const row = page.locator('.table-row').filter({has:page.getByText(item.title,{exact:true})});
    await expect(row.locator('.col-name')).toHaveText(item.title);
    await expect(row.locator('.col-course')).toHaveText(course.title);
    await expect(row.locator('.col-status')).toHaveText(labels[i]);
    await expect(row.locator('.col-date')).toHaveText(['29.11','05.01','—','—'][i]);
  }
});

test('MT-VOLUME — поиск 101-го теста из второй страницы API', async ({page}) => {
  const all = Array.from({length:101},(_,i)=>({testId:'qa-'+i,title:'QA volume '+(i+1),statusTest:'CREATED',amountQuestions:'2'}));
  const pages = new Set<number>();
  await page.route(apiEndpointMatches('tests'), route=>{
    const params = new URL(route.request().url()).searchParams;
    const n = Number(params.get('page') || 0), size = Number(params.get('size') || 100);
    pages.add(n);
    const content = all.slice(n*size,(n+1)*size);
    return route.fulfill({json:{content,number:n,size,totalElements:all.length,totalPages:Math.ceil(all.length/size),last:(n+1)*size>=all.length,first:n===0}});
  });
  await page.getByRole('link',{name:'Мои тесты',exact:true}).click();
  await expect(page.getByText('QA volume 1',{exact:true})).toBeVisible();
  console.log('MT-VOLUME displayed='+await page.locator('.table-row').count()+' of 101');
  await page.getByPlaceholder('Поиск по названию').fill('QA volume 101');
  try { await expect(page.getByText('QA volume 101',{exact:true})).toBeVisible(); }
  finally { console.log('MT-VOLUME requested pages='+[...pages].join(',')); }
});

test('MT-OFFLINE — обрыв запроса не должен выглядеть как успешный пустой список', async ({page}) => {
  await page.route(apiEndpointMatches('tests'), route=>route.abort('connectionrefused'));
  await page.getByRole('link',{name:'Мои тесты',exact:true}).click();
  await expect(page.getByText('Не удалось загрузить тесты',{exact:true})).toBeVisible();
  await expect(page.getByText('Тесты не найдены',{exact:true})).toHaveCount(0);
});
