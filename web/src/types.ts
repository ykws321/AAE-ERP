// Формы ответов сервера. Источник правды: схемы в backend/apps/*/api.py.

export type Contact = {
  id: number;
  name: string;
  phone: string;
  kind: "mobile" | "landline";
  is_primary: boolean;
};

export type Client = {
  id: number;
  name: string;
  city: string;
  activity: string;
  status: string;
  status_text: string;
  contact_person: string;
  bin: string;
  address: string;
  email: string;
  site: string;
  note: string;
  manager_name: string;
  // Клиент этого сотрудника: он может передать его другому (T63). В списке поля нет.
  mine?: boolean;
  // Менеджер последнего заказа или сделки, когда поле карточки пустое.
  owner_name: string;
  last_contact_on: string | null;
  next_contact_on: string | null;
  next_step: string;
  task_status: string;
  mailing_consent: boolean;
  mailing_consent_at: string | null;
  contacts: Contact[];
  // Лид: открытая сделка в воронке «Новый клиент» (S70).
  lead: boolean;
  // Дни без заказа и порог: только в списке «Под риском» (T62).
  rhythm: { days: number; threshold: number; status: string; agreed: Agreed | null } | null;
};

export type ClientPage = {
  total: number;
  cities: string[];
  // Чьих клиентов можно выбрать: менеджеру — своих, отделу — любого продавца (T62, круг 77).
  managers: { id: number; name: string }[];
  items: Client[];
};

export type ImportRow = {
  position: number;
  sheet: string;
  number: number;
  action: "new" | "merge_existing" | "merge_file" | "skip";
  matched_by: string;
  problems: string[];
  parsed: {
    name: string;
    city: string;
    contact: string;
    manager: string;
    phones: { number: string; kind: string; label: string }[];
    target_text: string;
  };
};

export type ImportStats = {
  rows: number;
  new: number;
  merge_existing: number;
  merge_file: number;
  skip: number;
  phones: number;
  problems: Record<string, number>;
  // merged — одинаковых слила CRM, pairs — новые вопросы о похожих клиентах.
  result?: {
    created: number;
    updated: number;
    unchanged: number;
    skipped: number;
    merged?: number;
    pairs?: number;
  };
};

export type ImportData = {
  id: number;
  file_name: string;
  status: "preview" | "committed";
  sheets: { name: string; rows: number; header: boolean }[];
  options: { city_from_sheet?: boolean };
  fields: string[];
  columns: { index: number; title: string; samples: string[] }[];
  mapping: Record<string, number | null>;
  stats: ImportStats;
  rows: ImportRow[];
};

export type Price = {
  type: string;
  value: string;
  currency: string;
  period: string;
  // Отметка 1С «Цена включает НДС» (D-354). Ответа нет — о НДС CRM не говорит.
  with_vat?: boolean;
};

export type Product = {
  id: number;
  code: string;
  name: string;
  article: string;
  unit: string;
  group_name: string;
  pack_size: string | null;
  pack_unit: string;
  other_codes: string[];
  prices: Price[];
  // Замены товара (S35): закуп задаёт их вручную.
  substitutes: ProductRef[];
  // Свободный остаток 1С (S04): без документов и с документами. Остатки не готовы — null.
  free_without: string | null;
  free_with: string | null;
  // Документ о качестве (D-310). null — его нет или у роли нет раздела «Документы».
  quality?: Pick<LibraryFile, "id" | "valid_until" | "expired"> | null;
};

export type ProductRef = {
  id: number;
  code: string;
  name: string;
  unit: string;
};

export type ProductPage = {
  total: number;
  synced_at: string | null;
  price_types: string[];
  // Закупочные типы цен (T93): только тому, кому их открыл владелец. В сообщение не вставить.
  cost_types?: string[];
  items: Product[];
  // Остатки 1С (S04): «ready»; «none» — среза нет; «no_modes» — складам не задан режим;
  // «hidden» — у роли нет заказов и склада: остаток ей не показывается.
  stock_state: "ready" | "none" | "no_modes" | "hidden";
  two_bases: boolean;
  stock_at: string | null;
};

export type Pair = {
  id: number;
  score: number;
  reasons: string[];
  low: Client;
  high: Client;
  needs_head: boolean;
};
// Покупатель 1С без карточки CRM (T72): продажи за год и похожие карточки.
export type Buyer = {
  id: number;
  name: string;
  bin: string;
  sum: string;
  sales: number;
  last_on: string;
  cards: { reason: string; client: Client }[];
};
export type BuyerPage = { total: number; items: Buyer[] };
export type UnfilledPage = {
  total: number;
  cities: string[];
  activities: string[];
  items: Client[];
};
export type PairPage = { total: number; items: Pair[] };

export type GroupItem = {
  id: number;
  code: string;
  is_main: boolean;
  prices: number;
  // Остаток за этим кодом. null — среза нет или роль остатков не видит (D-182).
  stock: string | null;
};
export type Group = { id: number; name: string; unit: string; chosen: boolean; items: GroupItem[] };
export type GroupPage = { total: number; copies: number; items: Group[] };

export type Merge = {
  id: number;
  name: string;
  city: string;
  created_at: string;
  auto: boolean;
  by: string;
  reasons: string[];
  undone: boolean;
  // Слияние, которое отменяют раньше этого: карточка пришла вместе с ним.
  first?: string;
  // Карточка, которую вернула отмена.
  back?: number | null;
};

export type DealsMeta = {
  funnels: { code: string; stages: { code: string; minutes: number | null }[] }[];
  // Сделки этих воронок создаёт только система: «Возврат клиента».
  system_funnels: string[];
  facts: string[];
  reasons: string[];
  sources: string[];
  // away — в отпуске: работу ведёт другой (D-302).
  people: { id: number; name: string; role: string; away?: boolean }[];
};

export type TaskItem = {
  id: number;
  deal_id: number;
  // Задача претензии открывает претензию, а не её сделку.
  claim_id: number | null;
  client: string;
  funnel: string;
  kind: string;
  title: string;
  due_at: string;
  state: string;
  overdue: boolean;
  assignee: string;
  // Свою отметку «Готово» человек ещё может снять (D-237).
  can_reopen: boolean;
};

export type Deal = {
  id: number;
  funnel: string;
  stage: string;
  result: string;
  source: string;
  title: string;
  client_id: number;
  client: string;
  city: string;
  owner_id: number | null;
  owner: string;
  stage_at: string;
  due_at: string | null;
  overdue: boolean;
  has_task: boolean | null;
  // Компания написала первой и ждёт ответа клиента (T62, круг 74).
  waits?: boolean;
  // Клиент уже отказывался и вернулся (D-313).
  back?: boolean;
  created_at: string;
  closed_at: string | null;
  lost_reason: string;
};

// Отказы воронки за 30 дней.
export type LostDeals = {
  total: number;
  reasons: { code: string; total: number }[];
  deals: (Deal & { lost_note: string })[];
};

export type DealEvent = {
  action: string;
  at: string;
  by: string;
  data: Record<string, unknown>;
  // Кому передали сделку: "" — никому. Какую задачу поставили, сделали или вернули.
  whom?: string;
  task?: { title: string; kind: string } | null;
};

export type DealFull = Deal & {
  // Этапы, на которые сделку можно перевести сейчас.
  next_stages: string[];
  // Этап, который откроют условия клиента. Пусто — ждать нечего.
  needs_terms: string;
  // Претензия этой сделки: этапы меняются в ней.
  claim_id: number | null;
  // Отказ ещё можно снять. Прошлый отказ этого клиента (D-313).
  can_return?: boolean;
  before?: { at: string; reason: string; note: string; owner: string } | null;
  // Первый заказ подтверждён: сделку закроет его оплата.
  placed?: boolean;
  missing: string[];
  facts: Record<string, string>;
  lost_note: string;
  // Чего клиент ждёт: об этом спрашивает отказ (D-327).
  client_waits?: ClientWait[];
  // Ответственный не видит переписку с клиентом: название номера или пустая строка.
  closed_chat: string | null;
  tasks: TaskItem[];
  events: DealEvent[];
};

export type RhythmSignal = {
  code: string;
  status?: string;
  days?: number;
  threshold?: number;
  usual?: string;
  now?: string;
  groups?: string[];
};

// Клиент под риском, с которым дело уже идёт: заказ ждёт отгрузки («ordered», дня нет) или
// менеджер записал результат и день (D-262).
export type Agreed = { outcome: string; on: string | null };

// Ритм заказов клиента (S24).
export type RhythmRow = {
  client_id: number;
  client: string;
  city: string;
  orders: number;
  last_order_on: string;
  interval_days: number | null;
  threshold_days: number;
  expected_on: string;
  days: number;
  ratio: string;
  status: string;
  signals: RhythmSignal[];
  owner: string;
  agreed?: Agreed | null;
};

export type Day = {
  // Сделки без менеджера: список приходит тому, кто видит все сделки.
  free: Deal[];
  // Сделки ждут условий клиента: список приходит тому, кто их утверждает.
  terms: Deal[];
  overdue: TaskItem[];
  today: TaskItem[];
  later: number;
  leads: Deal[];
  idle: Deal[];
  open: number;
  due: RhythmRow[];
  risk: RhythmRow[];
  // Сколько в каждом списке всего: строк приходит меньше.
  totals: Record<
    "free" | "terms" | "overdue" | "today" | "leads" | "idle" | "due" | "risk",
    number
  >;
};

// Экран дня по роли (S46). Блок приходит, только если у роли есть право на его данные.
// Сбои CRM (T92, T100): место, причина и версия экрана; у сбоя сервера версии нет.
export type ScreenFaults = {
  items: {
    place: string;
    cause: string;
    build: string;
    times: number;
    last_at: string;
    last_by: string;
  }[];
};

export type Trouble = {
  kind: string;
  free: number | null;
  at: string | null;
  until?: string | null;
  jobs?: string[] | null;
};

export type RoleDay = {
  sales: boolean;
  money: { key: string; kind: string; value: string | number | null }[] | null;
  exchange: { state: string; at: string | null; base?: string | null } | null;
  // Беды (D-246): диск, копия базы, служба заданий, сертификат, сводка — владельцу, заявки с
  // сайта — тому, у кого есть «Сайт». jobs — коды фоновых заданий, которые падают.
  troubles?: Trouble[] | null;
  risk: number | null;
  dialogs: {
    count: number;
    late: number;
    norm_minutes: number;
    no_number?: boolean;
    items: { dialog_id: number; name: string; since: string; late: boolean }[];
  } | null;
  drafts: number | null;
  // Лист ожидания (S35): товар пришёл, клиенту ещё не сообщили.
  arrived?: number | null;
  // Вопросы клиентов о товаре, которого нет (S80).
  asks?: number | null;
  // Решение по претензии принято, а клиент о нём не знает (T62, круг 74).
  answers?: Pick<Claim, "id" | "client" | "product" | "decision">[] | null;
  stuck?: number | null; // диалоги, где сообщение человека или агента не ушло (T62)
  // Ответы 1С по актам сверки, которые человек просил и ещё не видел (T62).
  acts?:
    | (Pick<ClientAct, "id" | "status" | "number" | "error"> & {
        client_id: number;
        client: string;
      })[]
    | null;
  // Ответы технолога о документах о качестве для заказов этого менеджера (D-310).
  papers?: { order_id: number; client: string; ready: number; refused: number }[] | null;
  // Задачи закупа (S65, D-147): РОП и менеджеры по закупу.
  purchases?: number | null;
  supply?: number | null;
  // Что закупить (T62, круг 74): сколько товаров и первые из них. Закупщику.
  to_buy?: { count: number; rows: BuyRow[] } | null;
  // Проверка оплат (T32): строки без отметки и обещания на сегодня.
  payments?: number | null;
  load:
    | {
        user_id: number;
        name: string;
        active: boolean;
        open: number;
        overdue: number;
        today: number;
        rest?: number; // отключённый: заказы, образцы и клиенты, которые остались за ним
        away?: boolean; // в отпуске
      }[]
    | null;
  handovers?: Leave[] | null;
  approvals: {
    campaigns: number | null;
    claims: { count: number; late: number } | null;
    // Разделов сайта в черновике: их публикует этот человек (T62, круг 75).
    site: number | null;
    // Месяц, чей план ждёт утверждения (T62, круг 77).
    plan: string | null;
    // Черновиков сетки бонусов, которые ждут ввода в работу (T62, круг 78).
    grids: number | null;
  } | null;
  // Месяц без плана: тому, кто составляет план.
  plan_missing: string | null;
  // paused — запуски, которые встали на паузу сами; lessons — уроки ждут этого человека.
  agent: {
    sent: number;
    handoffs: number;
    drafts: number;
    paused: number;
    lessons: number;
    // Клиенты без ответа: агент не смог, человек диалог не открыл. Причина — код ошибки.
    failed?: number;
    failed_reason?: string;
  } | null;
  missing: { product_id: number; name: string; clients: number; lines: number }[] | null;
  missing_days: number | null;
  // Лист ожидания и воронка отдела: блоки РОП (S49).
  waiting: number | null;
  funnel: {
    funnel: string;
    stages: { code: string; total: number; late: number }[];
    won: number;
    lost: number;
  } | null;
};

// Передача работы сотрудника (S48): что уйдёт новому сотруднику.
export type WorkOf = {
  user_id: number;
  name: string;
  deals: number;
  tasks: number;
  rhythm: number;
  orders: number;
  waiting: number;
  samples: number;
  // Работает ли человек сейчас и кому можно отдать его работу (D-302).
  active?: boolean;
  people?: Taker[];
};
// closed — раздача: сколько клиентов человек не увидит в чате.
export type Taker = { id: number; name: string; deals: number; away: boolean; closed?: number };
// Итог передачи: «closed» — клиенты, чью переписку новый сотрудник не видит, handover — запись,
// по которой работу возвращают.
export type Moved = WorkOf & { closed: number; handover?: number | null };
export type Spread = {
  people: { id: number; name: string; deals: number; closed: number }[];
  handovers: number[];
};
// Работа, переданная на время. role — кто в этой строке я: source — в отпуске, target — замещаю.
export type Leave = {
  id: number;
  source: string;
  target: string;
  role: string;
  since: string;
  until: string | null;
  over: boolean;
};

export type FunnelSettings = {
  stages: { funnel: string; stage: string; default: number | null; minutes: number | null }[];
  rhythm: Record<string, string | number>;
  rhythm_default: Record<string, string | number>;
  limits?: Record<string, [number, number]>; // от и до; прежний сервер их не отдаёт
  can_edit: boolean;
};

export type Board = {
  stages: { code: string; total: number; deals: Deal[] }[];
  // Открытые сделки по воронкам: код воронки → число.
  funnels: Record<string, number>;
  won: number;
  lost: number;
};

export type ChatPerson = { id: number; name: string; role: string; works?: boolean };

export type ChatChannel = {
  id: number;
  kind: string;
  title: string;
  phone: string;
  state: string;
  mode: string;
  lead_rule: string;
  owner_id: number | null;
  members: ChatPerson[];
  dialogs: number;
  gap_seconds: number;
  typing_on: boolean;
  typing_cps: number;
  typing_max: number;
  // Рассылки номера (D-062): 2 лимита в день, пауза, часы и дни. В переписке лимитов нет.
  mailing_new_limit: number;
  mailing_known_limit: number;
  mailing_pause_from: number;
  mailing_pause_to: number;
  hours_from: string;
  hours_to: string;
  send_days: string;
  // Пауза по сигналу риска от WhatsApp.
  paused: boolean;
  pause_reason: string;
  history_progress: number | null;
  history_count: number;
  history_done_at: string | null;
  // Почтовый ящик (S25). Пароль сервер не отдаёт: только признак «задан».
  mail_address: string;
  imap_host: string;
  imap_port: number;
  smtp_host: string;
  smtp_port: number;
  mail_login: string;
  mail_password_set: boolean;
  link_error: string;
  // Связи нет с этого времени, и отключил номер не человек: сообщения клиентов не приходят (T62).
  lost_at?: string | null;
  ig_username: string;
  // Сколько раз номер написал первым: сегодня и за 7 дней (S76).
  first_today: number;
  first_week: number;
  // Метка номера (S68): 1–4 — точка cat-1…4, 0 — «Другие». Одна у всех сотрудников.
  label: number;
};

// Номер на паузе и номер без связи: строки экрана «Мой день».
export type ChatAlerts = {
  items: { channel_id: number; title: string; reason: string; paused_at: string }[];
  // Поле новее открытой вкладки сервера: на время обновления его может не быть (D-218).
  lost?: { channel_id: number; title: string; kind: string; lost_at: string }[];
  blind?: { owner: string; title: string; clients: number }[];
};

export type ChatChannels = { items: ChatChannel[]; people: ChatPerson[]; rules: string[] };

// С чего открыть «Сообщения»: диалог, черновик ответа и вид списка рядом.
export type ChatStart = { id: number | null; text: string; kind: string };

// Человек клиента, которому можно отправить файл.
export type Recipient = {
  id: number;
  phone: string;
  name: string;
  is_primary: boolean;
  // С человеком ещё не писали, а номеров у сотрудника 2 и больше: с какого начать.
  numbers?: { id: number; title: string }[];
};
// Кому и с какого номера уйдёт файл: поля запроса отправки.
export type Addressee = { contact_id: number | null; channel_id?: number };

export type ChatDialog = {
  id: number;
  channel_id: number;
  // Вид канала: «email» — ящик почты без голосовых, реакций и правки (S25).
  channel_kind: string;
  // Адрес отправителя письма. У диалога WhatsApp пусто.
  address: string;
  channel: string;
  title: string;
  phone: string;
  client_id: number | null;
  client: string;
  // Подпись телефона в карточке клиента: «Айгуль, бухгалтер».
  contact?: string;
  is_personal: boolean;
  is_staff: boolean;
  // «Ведёт человек»: агент не отвечает в диалоге.
  human_only: boolean;
  unread: number;
  last_at: string | null;
  stuck?: string; // сообщение не ушло: failed или unsure (T62)
  last_text: string;
  // Вид последнего сообщения: строка списка называет его, когда текста нет.
  last_kind: string;
  // Лид: диалог без карточки клиента или клиент с открытой сделкой лида (S70).
  lead: boolean;
};

export type ChatMessage = {
  id: number;
  direction: "in" | "out";
  origin: string;
  kind: string;
  // Тема письма (S25). У сообщения WhatsApp пусто.
  subject: string;
  text: string;
  status: string;
  author: string;
  sent_at: string;
  media: { url: string; mime: string; name: string; size: number } | null;
  media_error: boolean;
  transcript: string;
  // Отказ службы расшифровки (T30): код ошибки; пусто — отказа нет.
  transcript_error: string;
  transcribing: boolean;
  fail: string;
  due_at: string | null;
  held: boolean;
  // Звонок собеседника: итог и признак видеозвонка. У сообщения итог пуст.
  call_state: string;
  call_video: boolean;
  // Действия S29: цитата ответа, реакции сторон, правка, удаление у всех и отметки.
  quote: ChatQuote | null;
  reactions: { client?: string; company?: string };
  edited: boolean;
  original_text: string;
  deleted: "" | "client" | "company";
  pinned: boolean;
  starred: boolean;
  forwarded: boolean;
  // Сообщение вида «контакт»: карточки контактов.
  contacts: ContactCard[];
  // Файл из базы файлов (S30): номер файла базы.
  library_id: number | null;
};

// Файл базы (S30): раздел «Документы» и окно выбора в сообщениях.
export type LibraryFile = {
  id: number;
  title: string;
  kind: string;
  note: string;
  valid_until: string | null;
  expired: boolean;
  soon?: boolean; // срок выйдет за 30 дней: пора менять документ (T62)
  products: { id: number; name: string }[];
  name: string;
  mime: string;
  size: number;
  sent: number;
  archived: boolean;
  created_at: string;
  // Текст файла для агента (S74): ok, empty, unsupported, failed; пусто — ещё не прочитан.
  text_state: string;
  text_chars: number;
};

export type LibraryPage = { total: number; items: LibraryFile[] };

// Файл базы в ответе агента: номер и название.
export type FileRef = { id: number; title: string };

export type ContactCard = { name: string; phone: string; company: string };

// Короткий вид сообщения: цитата ответа, закреплённое и избранное.
export type ChatQuote = {
  id: number;
  direction: "in" | "out";
  kind: string;
  text: string;
  author: string;
  sent_at: string;
  deleted: string;
};

// Итог пересылки по каждому диалогу: сколько встало в очередь и код отказа.
export type ForwardResult = { dialog: number; sent: number; error: string };

// Подсказка для поля ввода: человек пишет первым? Тогда запрет: «стоп» или пауза номера.
export type ChatCompose = {
  opener: boolean;
  blocked: string;
};

export type ChatFeed = {
  dialog: ChatDialog;
  can_send: boolean;
  can_transcribe: boolean;
  // Собеседник просил не писать ему первым.
  stopped: boolean;
  compose: ChatCompose;
  items: ChatMessage[];
  // Закреплённые сообщения диалога и избранное человека: новые сверху.
  pinned: ChatQuote[];
  starred: ChatQuote[];
};

export type SecretRow = {
  name: string;
  is_set: boolean;
  readable: boolean;
  updated_at: string | null;
  updated_by: string;
};

export type AgentPolicy = {
  drafts_on: boolean;
  intro: string;
  model: string;
  effort: string;
  daily_limit: number;
  key_set: boolean;
  calls_today: number;
  work_from: string;
  work_to: string;
  work_days: string;
  wait_minutes: number;
  handoff_text: string;
  prices_on: boolean;
  // Тип цен для клиента без условий (D-347): пусто — цену назовёт менеджер.
  price_type_id?: number | null;
  price_types?: { id: number; name: string }[];
  foreign_types?: PriceKind[]; // не в тенге (D-353)
  // Типы цен без НДС: такую цену называет менеджер (D-354).
  bare_types?: string[];
};

export type AgentState = {
  stopped: boolean;
  stopped_at: string | null;
  stopped_by: string;
  // Почему работающие запуски молчат: нет ключа модели, кончился лимит.
  blocked?: string;
  learn: number;
  draft: number;
  auto: number;
  paused: number;
  can_stop: boolean;
  can_resume: boolean;
  can_review: boolean;
  can_edit: boolean;
};

export type AgentLaunch = {
  id: number;
  // Имя агента (S73). Пусто — экран пишет скилл задачи.
  name: string;
  skill: string;
  // Свои скиллы агента (S73).
  skills: { id: number; title: string }[];
  // Проба версии скилла (S73): запуск «обучение» на 20 диалогов.
  probe: { skill_id: number; title: string; number: number } | null;
  function: string;
  circle: string;
  channel_ids: number[];
  channels: string[];
  hours: string;
  max_messages: number | null;
  volume: number | null;
  daily_dialogs: number;
  intro: string;
  model: string;
  effort: string;
  stop_on_complaint: boolean;
  state: "on" | "paused" | "off";
  reason: string;
  // Пауза: когда и диалог, из-за которого она встала (T62, круг 77).
  paused_at: string | null;
  pause_dialog_id: number | null;
  pause_who: string;
  created_by: string;
  started_at: string | null;
  updated_at: string;
  stats: {
    dialogs: number;
    dialogs_today: number;
    answers: number;
    handoffs: number;
    drafts_used: number;
    drafts_clean: number;
  };
};

export type AgentReadiness = {
  skill: string;
  days: number;
  shadow: number;
  reviewed: number;
  match: number;
  critical_last50: number;
  drafts: number;
  drafts_clean: number;
};

export type AgentLaunches = {
  items: AgentLaunch[];
  readiness: AgentReadiness[];
  // Сквозные скиллы: работают в каждом ответе агента (S72).
  cross: string[];
  channels: { id: number; title: string }[];
  // Свои скиллы с рабочей версией для карточки запуска (S73).
  own: { id: number; title: string }[];
  can_edit: boolean;
};

// Скиллы агента в базе (S73): версии текста и проба на 20 диалогах.
export type AgentProbe = {
  launch_id: number;
  task: string;
  state: "on" | "paused" | "off";
  dialogs: number;
  of: number;
  reviews: Record<string, number>;
};

export type AgentSkillVersion = {
  id: number;
  number: number;
  text: string;
  note: string;
  author: string;
  created_at: string;
  active: boolean;
  was_active: boolean;
  probe: AgentProbe | null;
};

export type AgentSkill = {
  id: number;
  code: string;
  title: string;
  part: "cross" | "task" | "own";
  active: number | null;
  versions: number;
  tasks: string[];
  history?: AgentSkillVersion[];
};

export type AgentSkills = {
  items: AgentSkill[];
  tasks: string[];
  can_edit: boolean;
  can_activate: boolean;
};

export type AgentRun = {
  id: number;
  skill: string;
  // Ответ пробы версии скилла (S73).
  probe: { title: string; number: number } | null;
  function: string;
  status: string;
  reason: string;
  dialog_id: number;
  who: string;
  client_text: string;
  // Вид сообщения клиента: у фото и голосового текста нет.
  client_kind?: string;
  text: string;
  note: string;
  human_text: string;
  review: string;
  review_note: string;
  reviewed_by: string;
  delivery: string;
  // Урок из комментария разбора. Урока нет — пустые строки.
  lesson_state: string;
  lesson_text: string;
  files: FileRef[];
  created_at: string;
};

// Изучение переписки 1 номера агентом (D-063). Пустое состояние: агент номер не изучал.
export type AgentStudy = {
  channel_id: number;
  title: string;
  state: "" | "run" | "done";
  total: number;
  done: number;
  examples: number;
  digest: "" | "wait" | "done" | "no_key" | "failed";
  summary: string;
  files: { kind: string; name: string; count: number }[];
  finished_at: string | null;
};

export type AgentLearning = {
  studies: AgentStudy[];
  examples: Record<string, number>;
  lessons: Record<string, number>;
  can_edit: boolean;
};

// Источник факта профиля: сообщение переписки.
export type FactSource = { message: number; at: string; channel: string };

export type ProfileFact = {
  id: number;
  field: string;
  value: string;
  state: "new" | "confirmed" | "removed";
  // Пусто: факт написал менеджер.
  sources: FactSource[];
  by: string;
  changed_at: string | null;
};

// ИИ-профиль клиента (D-064). Пустое состояние: профиля нет.
export type ClientProfile = {
  state: "" | "wait" | "ready" | "no_data" | "no_key" | "failed";
  built_at: string | null;
  messages: number;
  facts: ProfileFact[];
};

export type AgentLesson = {
  id: number;
  source: "review" | "history";
  skill: string;
  situation: string;
  answer: string;
  review: string;
  comment: string;
  text: string;
  state: "wait" | "held" | "on" | "off" | "empty";
  topic: string;
  author: string;
  edited: boolean;
  switched_by: string;
  switched_at: string | null;
  created_at: string;
};

export type AgentCost = {
  day: string;
  skill: string;
  calls: number;
  tokens_in: number;
  tokens_out: number;
};

export type AgentDraft = {
  id: number;
  status: "ready" | "handoff";
  reason: string;
  text: string;
  note: string;
  instruction: string;
  message_id: number;
  files: FileRef[];
  created_at: string;
};

export interface JobsState {
  worker_alive: boolean;
  worker_seen_at: string | null;
  queued: number;
  running: number;
  failed_day: number;
  last_failed: { kind: string; error: string; finished_at: string }[];
  stood?: { since: string; until: string }[];
}

// Раздел «1С» консоли (S63): обмен, нагрузка на 1С, ключи коннектора без значений.
export interface OnecLoad {
  runs: number;
  measured: number;
  requests: number;
  read_seconds: number;
  slowest: number | null;
}

export interface OnecRun {
  run: string;
  connector: string;
  started_at: string;
  finished_at: string | null;
  state: "done" | "running" | "broken" | "refused";
  mode: "" | "full" | "changes" | "replay";
  requests: number | null;
  read_seconds: number | null;
  slowest: number | null;
  records: number | null;
  changes: number;
  gone: number;
  built: boolean;
}

// База 1С (D-169): официальная — с документами, вторая — без документов.
export type OnecBase = "main" | "second";

export interface OnecToken {
  id: number;
  name: string;
  base: OnecBase;
  is_active: boolean;
  created_at: string;
  last_seen_at: string | null;
}

export interface OnecOverview {
  state: "ok" | "late" | "broken" | "never";
  at: string | null;
  interval_minutes: number | null;
  slow_limit: number | null;
  day: OnecLoad;
  week: OnecLoad;
  runs: OnecRun[];
  tokens: OnecToken[];
  // Склады 1С и режим документов (S35).
  warehouses: OnecWarehouse[];
  // Типы цен 1С и назначение (D-336). Сервер до обновления их не присылает.
  price_types?: OnecPriceType[];
}

export interface OnecPriceType {
  id: number;
  name: string;
  use: "" | "sale" | "cost";
  prices: number;
}

export interface OnecWarehouse {
  id: number;
  name: string;
  base: OnecBase;
  docs: "" | "with" | "without" | "both";
  lines: number;
}

export interface BackupState {
  state: "off" | "none" | "ok" | "stale" | "failed";
  finished_at: string | null;
  error: string;
  last_ok_at: string | null;
  last_ok_name: string;
  size: number;
  copies: number;
  oldest_on?: string | null;
  keep: number;
  disk: { free: number; total: number; low: boolean } | null;
}

export interface VoiceState {
  provider: string;
  auto: boolean;
  own_on: boolean;
  key_set: boolean;
  active: string;
}

// Раздел «Прайс» (S34).
export interface PriceIndustry {
  id: number;
  updated_at: string;
  name: string;
  keywords: string;
  groups: string[];
  products: number[];
  excluded: number[];
  related: number[];
  count: number;
  // Рубрики и товары индустрии, которых в прайсе больше нет (D-234).
  gone_groups: string[];
  gone_products: number[];
}

export interface PriceKind {
  id: number;
  name: string;
  currency: string;
}

export interface PriceSetup {
  industries: PriceIndustry[];
  groups: { name: string; count: number }[];
  price_types: PriceKind[];
  foreign_types?: PriceKind[]; // не в тенге: техкарта их не берёт (D-353)
  names: Record<number, string>;
  synced_at: string | null;
  can_edit: boolean;
  can_send: boolean;
  can_discount: boolean;
  can_history: boolean;
}

// Техкарта клиента (S61): изделие клиента из наших товаров и его экономика.
export interface PriceCardLine {
  product_id: number;
  name: string;
  unit: string;
  qty: string;
  unit_qty?: string;
  price: string | null;
  cost: string | null;
  month_qty: string;
  month_sum: string | null;
  // Товара больше нет в каталоге: карта с такой строкой не сохранится.
  gone?: boolean;
  // Единица 1С уже другая: расход введён в прежней и в расчёт не входит (T62).
  unit_now?: string | null;
}

export interface PriceCard {
  id: number;
  name: string;
  industry_id: number | null;
  industry: string;
  sale_price: string;
  units_per_day: string;
  other_share: string;
  // На сколько изделий рецепт: расход строк и extra_cost — на весь рецепт, unit_… — на 1 изделие.
  batch?: number;
  extra_cost: string;
  price_type_id: number | null;
  price_type: string | null;
  updated_at: string;
  lines: PriceCardLine[];
  missing: number;
  unit_cost: string;
  unit_extra?: string;
  unit_other: string;
  unit_margin: string;
  margin_share: string;
  month_units: string;
  month_revenue: string;
  month_profit: string;
  month_ours: string;
  clients: number;
  segment_month: string;
}

export interface PriceCards {
  items: PriceCard[];
  can_edit: boolean;
}

// Поля окна техкарты: числа — текст поля, строки — товар с расходом на весь рецепт.
export interface CardDraft {
  name: string;
  industry_id: number | null;
  sale_price: string;
  units_per_day: string;
  other_share: string;
  batch: string;
  extra_cost: string;
  price_type_id: number | null;
  lines: { product_id: number; name: string; unit: string; qty: string; was?: string }[];
}

export interface PriceSpec {
  industries: number[];
  with_related: boolean;
  groups: string[];
  added: number[];
  removed: number[];
  price_types: number[];
  columns: string[];
  hide_empty: boolean;
  sort: "group" | "name";
  note: string;
  discount: string;
}

export interface PriceRow {
  id: number;
  code: string;
  name: string;
  article: string;
  unit: string;
  pack: string;
  group: string;
  prices: (string | null)[];
  period: string | null;
  why: string;
  industries: string[];
}

export interface PricePreview {
  items: PriceRow[];
  total: number;
  hidden: number;
  price_date: string | null;
  price_types: PriceKind[];
  industries: string[];
  discount: string;
}

export interface PriceTemplate {
  id: number;
  title: string;
  spec: PriceSpec;
  // Товары, добавленные вручную, которых в прайсе больше нет (D-234).
  gone_products: number[];
  created_by: string;
  mine: boolean;
  updated_at: string;
}

export interface PriceSending {
  id: number;
  title: string;
  list_id: number | null;
  rows: number;
  price_date: string | null;
  format: string;
  client_id: number | null;
  client_name: string;
  dialog_id: number | null;
  state: string;
  sent_by: string;
  sent_at: string;
  size: number;
  discount: string;
}

export interface PriceHistory {
  total: number;
  items: PriceSending[];
}

export interface PriceKindName {
  id: number;
  name: string;
}

export interface PriceClient {
  id: number;
  name: string;
  city: string;
  activity: string;
  industries: number[];
  // Тип цен из условий клиента: по нему CRM считает его заказ.
  price_type?: PriceKindName | null;
}

export interface PriceProduct {
  id: number;
  code: string;
  name: string;
  group: string;
  // Единица расхода в техкарте: у мешка 25 кг — «кг».
  measure: string;
}

export interface PriceHint {
  group: string;
  count: number;
  industries: number[];
  why: string;
}

export interface PriceHints {
  running: boolean;
  started_at: string | null;
  finished_at: string | null;
  error: string;
  made: number;
  items: PriceHint[];
}

// Раздел «Заказы» (S09, D-072).
// Товар, которого не было: закупщик не заказал, едет от поставщика, пришёл в 1С.
export type Supply = "" | "wait" | "ordered" | "came";

export interface OrderRow {
  id: number;
  client_id: number;
  client_name: string;
  owner: string;
  stage: string;
  stage_at: string;
  docs: string;
  deferral_days: number;
  // Складу цены не приходят: null.
  total: string | null;
  // Часть оплаты и остаток долга из 1С (T78). Клиент должен всю сумму или ничего — null.
  paid_sum?: string | null;
  left_sum?: string | null;
  lines: number | null;
  // Строки «товара нет», что с этим товаром и отметка склада «собран».
  missing: number;
  supply?: Supply;
  packed: boolean;
  shipped: boolean;
  created_at: string;
  due_on: string | null;
  reserved_until: string | null;
  reserve_released: boolean;
  returned: boolean;
  // Клиент отказался от оплаченного заказа: ждём возврата денег (D-305).
  refund_asked?: boolean;
  // Склад собрал коробку на прежний состав (D-307).
  old_box?: boolean;
  // Поводы из «Ждут вас». В остальных списках пусто.
  // Когда и куда везти (T75). Способ не назван — пустая строка.
  ship_on: string | null;
  ship_way: "" | "delivery" | "pickup";
  ship_to: string;
  // Накладная 1С, по номеру которой нашли этот заказ (T62, круг 100).
  waybill?: string;
  bill?: string; // и счёт 1С (T88)
  reasons: string[];
}

export interface OrderList {
  total: number;
  counts: Record<string, { count: number; sum: string | null }>;
  items: OrderRow[];
}

export interface OrderCheck {
  code: string;
  level: "block" | "approval" | "info";
  lines?: number;
  days?: number;
  allowed?: number;
  debt?: string;
  limit?: string;
  orders?: number;
  sum?: string;
  at?: string | null;
}

export interface OrderLine {
  id: number;
  position: number;
  product_id: number;
  code: string;
  name: string;
  unit: string;
  pack_base: string | null;
  pack_label: string;
  packs: string | null;
  quantity: string;
  list_price: string | null;
  price: string | null;
  manual: boolean;
  amount: string | null;
  // Товара нет: склад или отдел продаж (D-148).
  // Товара больше нет в каталоге: строка черновика не сохранится.
  gone?: boolean;
  // Цена 1С, если она изменилась, пока заказ не ушёл в резерв (T62).
  price_now?: string | null;
  // Единица 1С уже другая: количество строки введено в прежней (T62).
  unit_now?: string | null;
  missing: boolean;
  missing_note: string;
  missing_at: string | null;
  // Остаток 1С и свободный остаток в базовой единице (S35). Среза остатков нет — null.
  stock: string | null;
  free: string | null;
  // 2 базы 1С (S69, D-169): свободно на складе и с документами. 1 база — null.
  free_shelf: string | null;
  free_docs: string | null;
  // Замены со свободным остатком, когда товара не хватает (S35).
  substitutes: OrderSubstitute[];
  // Задача закупа (S65, D-147): «Заказали у поставщика», затем поступление 1С.
  purchase_ordered_at: string | null;
  purchase_ordered_by: string;
  purchase_note: string;
  purchase_received: { day: string; number: string } | null;
}

// Задача закупа: строка «товара нет», поступления 1С ещё нет (S65, D-147).
// Товар к закупу на экране дня: строка отчёта «Что закупить».
export type BuyRow = {
  product_id: number;
  product: string;
  unit: string;
  order_qty: string;
  stock_qty: string | null;
  week_qty: string;
  signal: string;
};

export interface PurchaseTask {
  order_id: number;
  line_id: number;
  client: string;
  docs: string;
  product_id: number;
  product: string;
  code: string;
  unit: string;
  quantity: string;
  missing_at: string | null;
  missing_by: string;
  missing_note: string;
  ordered_at: string | null;
  ordered_by: string;
  note: string;
}

export interface OrderSubstitute {
  product_id: number;
  code: string;
  name: string;
  unit: string;
  free: string;
}

// Лист ожидания (S35): клиент ждёт товар; приход в 1С даёт задачу менеджеру.
export interface WaitingItem {
  id: number;
  client_id: number;
  client: string;
  product_id: number;
  product: string;
  unit: string;
  quantity: string;
  docs: string;
  order_id: number | null;
  state: "waiting" | "arrived" | "done" | "cancelled";
  created_at: string;
  arrived_at: string | null;
  // С круга 93 (D-312): прежний сервер их не шлёт.
  rest?: boolean;
  order_stage?: string;
  owner?: string;
  mine?: boolean;
  can_close?: boolean;
  free?: string | null;
  gone?: boolean;
  supply?: "" | "ordered" | "refused";
  supply_note?: string;
  supply_at?: string | null;
  supply_by?: string;
}

// Чего ждут клиенты, по товарам (D-312): список закупа.
export interface SupplyItem {
  product_id: number;
  product: string;
  code: string;
  docs: string;
  unit: string;
  // Пусто — клиенты ждут товар в разных единицах.
  quantity: string | null;
  clients: number;
  since: string;
  supply: "" | "ordered" | "refused";
  note: string;
  supply_at: string | null;
  supply_by: string;
}

// Пара товаров из продаж 1С (S80): замена или «берут вместе». Отвечает человек.
export interface ProductPair {
  id: number;
  kind: "swap" | "together";
  product: ProductRef;
  other: ProductRef;
  clients: number;
}

// Вопрос клиента о товаре, которого нет (S80).
export interface ProductAsk {
  id: number;
  dialog_id: number;
  client_id: number;
  client: string;
  name: string;
  product: string;
  unit: string;
  text: string;
  sent_at: string;
}

export interface OrderFile {
  id: number;
  kind: string;
  name: string;
  size: number;
  added_by: string;
  added_at: string;
  sent_by: string;
  sent_at: string | null;
  state: string;
  // Документ 1С на прежний состав заказа (D-304).
  outdated?: boolean;
}

export interface OrderEvent {
  action: string;
  actor: string;
  at: string;
  times?: number;
  total?: string | null;
  // Уменьшение строки (D-304): что было и что стало.
  cut?: { product: string; was: string; now: string; unit: string } | null;
}

export interface OrderTerms {
  price_type_id: number | null;
  price_type: string;
  deferral_days: number;
  credit_limit: string;
  docs: string;
  updated_by: string;
  updated_at: string;
}

// Коробка собрана, а заказ потом изменили или отменили (D-307). quantity больше нуля — доложить.
export interface OldBox {
  at: string;
  apart_at: string | null;
  // pack — размер упаковки: кладовщик считает мешками и вёдрами.
  moves: { code: string; name: string; unit: string; quantity: string; pack: string }[];
}

export interface Order extends OrderRow {
  // Время правки: с ним уходят запись и отправка черновика (D-236).
  updated_at: string;
  client_city: string;
  owner_id: number | null;
  price_type_id: number | null;
  price_type: string;
  currency: string;
  deferral_days: number;
  note: string;
  checks: OrderCheck[];
  approval_note: string;
  approved_by: string;
  approved_at: string | null;
  submitted_at: string | null;
  docs_ready_at: string | null;
  docs_handed_at: string | null;
  paid_at: string | null;
  paid_by: string;
  shipped_at: string | null;
  shipped_by: string;
  packed_at: string | null;
  packed_by: string;
  // Когда сменили состав подтверждённого заказа.
  changed_at?: string | null;
  box?: OldBox | null;
  ship_note: string;
  closed_at: string | null;
  cancel_reason: string;
  cancel_note: string;
  repeat_of: number | null;
  lines_items: OrderLine[];
  // Время среза остатков 1С (S35).
  stock_at: string | null;
  files: OrderFile[];
  history: OrderEvent[];
  terms: OrderTerms | null;
  // Накладная в 1С (S10): задание коннектору своей базы заказа и его итог; у заказа с
  // документами при 2 базах — и документ второй базы (T43).
  onec_sale?: OnecSale | null;
  onec_sale_second?: OnecSale | null;
  // Счёт на оплату в 1С (T88). Складу он не виден.
  onec_bill?: OnecSale | null;
  // У клиента 2 покупателя 1С и больше, ТОО и ИП: на кого документы (D-331). Пусто — выбирать не
  // из кого. picked — выбран в этом заказе, last — в прошлом.
  onec_buyers?: { id: number; name: string; bin: string; picked: boolean; last: boolean }[];
  // Прежние адреса клиента — подсказка тому, кто меняет отгрузку.
  places: string[];
  // Документы о качестве товаров (D-310). null — у заказа их нет или роли они не нужны.
  quality?: OrderPapers | null;
  // Чего клиент ждёт по этому заказу: об этом спрашивает окно отмены (D-327).
  waits?: ClientWait[];
  actions: string[];
  skipped: number;
}

// Чего клиент ждёт: окно отказа называет эти записи (D-327).
export type ClientWait = Pick<WaitingItem, "id" | "product" | "quantity" | "unit">;

export type QualityFile = {
  id: number;
  title: string;
  valid_until: string | null;
  expired: boolean;
  products: string[];
  sent_at: string | null; // когда ушёл этому клиенту
};

export type OrderPapers = {
  files: QualityFile[];
  // Товары без действующего документа. state: "" — не просили, new — ждём, refused — не будет.
  none: {
    product_id: number;
    name: string;
    state: string;
    asked_at: string | null;
    note: string;
  }[];
  fresh: boolean; // ответ, которого менеджер заказа ещё не видел
};

// Документ о качестве, который ждут клиенты: товар и заказы, где о нём просят (D-310).
export type WantedPaper = {
  product: { id: number; name: string };
  code: string;
  asks: { order_id: number; asked_by: string; asked_at: string }[];
};

export interface OnecSale {
  base: "main" | "second";
  status: "queued" | "taken" | "done" | "failed";
  number: string;
  posted: boolean;
  error: string;
  error_text: string;
  created_at: string;
  done_at: string | null;
  // На прежний состав заказа. Заказ отменён, а она в 1С осталась. Её удалили в 1С (D-304).
  old?: boolean;
  left?: boolean;
  gone?: boolean;
}

// Запись журнала действий.
export interface AuditRow {
  id: number;
  created_at: string;
  actor_email: string;
  actor_name: string;
  action: string;
  object_type: string;
  object_id: string;
  // Имя объекта и имена вместо номеров в подробностях (D-238). Записи уже нет — номер.
  object_name?: string;
  names?: Record<string, string>;
  data: Record<string, unknown>;
  ip: string | null;
}

export interface AuditPerson {
  email: string;
  name: string;
}

// Раздел «Отчёты» (S39).
export interface ReportSetup {
  panels: string[];
  docs_panels: string[];
  undated_panels: string[];
  today: string;
  export: boolean;
}

export interface ForecastAnalysis {
  text: string;
  day: string | null;
  made_at: string | null;
  made_by: string;
}

export interface TelegramChat {
  id: number;
  name: string;
  morning: boolean;
  metrics: string[];
}

export interface TelegramState {
  on: boolean;
  token_set: boolean;
  bot_name: string;
  links: TelegramChat[];
}

// Утренняя сводка в WhatsApp (S56): получатели — сотрудники, у каждого свой набор чисел.
export interface SummaryRecipient {
  id: number;
  user_id: number;
  name: string;
  active: boolean;
  // Видит ли человек числа компании в CRM. Прежний сервер поля не отдаёт.
  sees?: boolean;
  phone: string;
  metrics: string[];
  sent_on: string | null;
  status: string;
  error: string;
}

export interface SummaryState {
  on: boolean;
  channel_id: number | null;
  channels: { id: number; title: string; working: boolean }[];
  people: { id: number; name: string; sees?: boolean }[];
  metrics: string[];
  max: number;
  recipients: SummaryRecipient[];
  // Сводка за вчера по частям: пример в форме. Старый ответ сервера его не знает.
  // behind: строка об остановке обмена, from_onec: числа, к которым она относится.
  sample?: {
    head: string;
    lines: Record<string, string>;
    foot: string;
    behind?: string;
    from_onec?: string[];
  };
}

export interface TelegramOwn {
  on: boolean;
  allowed: boolean;
  linked: boolean;
  morning: boolean;
}

export interface PlanLine {
  owner_id: number | null;
  group: string;
  metric: string;
  target: string;
}

export interface PlanView {
  month: string;
  status: string;
  lines: PlanLine[];
  // Цели прошлого месяца: ими начинают новый план (T62, круг 77).
  before: PlanLine[];
  // Утверждённые цели, пока правка ждёт директора; правки нет — null (D-346).
  approved_lines?: PlanLine[] | null;
  // Итог прошлого месяца по людям и группам (T62, круг 119).
  last?: {
    month: string;
    rows: { owner_id: number | null; group: string; shipped_sum: string; new_clients: number }[];
  };
  people: { id: number; name: string; active?: boolean }[];
  groups: string[];
  updated_by: string;
  updated_at: string | null;
  approved_by: string;
  approved_at: string | null;
  can_edit: boolean;
  can_approve: boolean;
}

// Сверка с прайсом Excel (T16, D-106): строка прайса и её товар 1С.
export interface CheckProduct {
  id: number;
  name: string;
  code: string;
  pack: string;
  pack_from_price: boolean;
  prices: { type: string; value: string }[];
}

export interface CheckRow {
  id: number;
  position: number;
  group: string;
  name: string;
  price: string | null;
  price_docs: string | null;
  pack: string;
  status: "auto" | "linked" | "absent" | "question";
  product: CheckProduct | null;
  candidates: CheckProduct[];
}

export interface PriceCheck {
  sheet: { file_name: string; uploaded_at: string; uploaded_by: string } | null;
  counts: Record<string, number | null>;
  rows: CheckRow[];
}

// Сетки бонусов (S59, D-105): правило — процент от базы, ступени за нового клиента или сумма.
export interface BonusRule {
  name: string;
  kind: "percent" | "steps" | "fixed";
  base: "shipped" | "paid" | "revenue_1c" | "margin_1c";
  who: "all" | "people";
  people: number[];
  gate: string;
  cap: string;
  scope?: "own" | "company";
  rate?: string;
  rates?: Record<string, string>;
  threshold?: string;
  unit?: "month" | "order";
  value?: "percent" | "amount";
  steps?: string[];
  event?: "new_client" | "order";
  amount?: string;
}

export interface BonusGrid {
  id: number;
  name: string;
  status: "draft" | "active" | "archive";
  since: string | null;
  until: string | null;
  rules: BonusRule[];
  updated_by: string;
  updated_at: string | null;
  activated_by: string;
  activated_at: string | null;
  // Сетка ждёт, что её введёт в работу тот, кто смотрит.
  waits?: boolean;
}

export interface BonusGrids {
  grids: BonusGrid[];
  people: { id: number; name: string; active?: boolean }[];
  can_edit: boolean;
  can_activate: boolean;
  // Человек видит только сетку в работе и свои правила в ней.
  own?: boolean;
}

export interface BonusPart {
  rule: number;
  name: string;
  kind: string;
  amount: string;
  note: string;
}

export interface BonusTest {
  months: string[];
  // Месяцы без плана: правило с порогом плана даёт в них 0.
  no_plan?: string[];
  rows: {
    month: string;
    owner_id: number;
    owner: string;
    bonus: string;
    current: string;
    grid: string;
    parts: BonusPart[];
  }[];
  people: { owner_id: number; owner: string; bonus: string; current: string }[];
  total: { bonus: string; current: string };
}

export interface ReportBar {
  key: string;
  kind: string;
  items: { key: string; value: string | number; count?: number }[];
}

export interface ReportTable {
  key: string;
  columns: { key: string; kind: string }[];
  rows: Record<string, unknown>[];
  // Строк всего: на экран приходит не больше предела таблицы.
  total: number;
}

export interface ReportPanel {
  panel: string;
  start: string;
  end: string;
  docs: string;
  tiles: { key: string; kind: string; value: string | number | null }[];
  tables: ReportTable[];
  bars: ReportBar[];
}

// Очередь раздела «Склад» и числа его представлений.
export interface StockQueue {
  items: OrderRow[];
  counts: Record<string, number>;
}

// Числа представлений раздела «Заказы».
export interface OrderCounts {
  attention: number;
  mine: number;
  all: number;
  waiting?: number;
}

export interface OrdersSetup {
  price_types: { id: number; name: string; currency: string }[];
  foreign_types?: PriceKind[]; // не в тенге: заказ их не берёт (D-353)
  synced_at: string | null;
  can_work: boolean;
  can_all: boolean;
  can_approve: boolean;
  can_terms: boolean;
  can_documents: boolean;
  can_pay: boolean;
  can_ship: boolean;
  // «Склад работает в CRM» (S65, D-148) и право менять эту настройку.
  warehouse_active: boolean;
  can_settings: boolean;
  // Режим накладной в 1С (A-022) и право его менять — бухгалтерия.
  onec_post: boolean;
  can_onec_post: boolean;
  reserve_days: number;
}

export interface OrderProduct {
  id: number;
  code: string;
  name: string;
  unit: string;
  group: string;
  pack_base: string | null;
  pack_label: string;
  price: string | null;
  price_date: string | null;
  // Остаток 1С и свободный остаток режима документов заказа (S35). Не готов — null.
  stock: string | null;
  free: string | null;
  // 2 базы 1С (S69, D-169): свободно на складе и с документами. 1 база — null.
  free_shelf: string | null;
  free_docs: string | null;
}

export interface ClientOrders {
  client_id: number;
  client_name: string;
  terms: OrderTerms | null;
  debt: string;
  overdue: string;
  overdue_orders: number;
  // Сальдо клиента в каждой базе 1С (T71): минус — его аванс, пусто — 1С о нём молчит.
  onec_debt?: string | null;
  onec_debt_second?: string | null;
  onec_debt_at?: string | null;
  // Лимит минус долг; условий нет — null (A-035).
  free_limit: string | null;
  orders: OrderRow[];
  // Все заказы клиента, которые видит сотрудник: строк в orders не больше 5.
  orders_total: number;
  frequent: {
    product_id: number;
    name: string;
    orders: number;
    packs: string | null;
    quantity: string;
  }[];
  rhythm: Omit<RhythmRow, "client_id" | "client" | "city" | "owner"> | null;
  // Класс ABC, сумма отгрузок за год и первая покупка; не покупал — null.
  value: { grade: string | null; sum: string; since: string } | null;
  can_terms: boolean;
  can_order: boolean;
}

// Сегмент от ИИ (S77): готовый фильтр сегмента и число клиентов в нём.
export type CampaignSuggestion = {
  title: string;
  why: string;
  target: {
    segment: string;
    city: string;
    product_id: number | null;
    group: string;
    group_without: string;
  };
  size: number;
  consent: number;
};

// Раздел «Кампании» (S40).
export type CampaignSetup = {
  segments: string[];
  // Номер рассылки: лимит в день и сколько сообщений рассылки ушло сегодня (S76).
  // kind: whatsapp или email — у кампании с ящика есть тема письма (S75).
  channels: { id: number; title: string; kind: string; limit: number; sent_today: number }[];
  groups: string[];
  can_work: boolean;
  can_approve: boolean;
  approval_from: number;
  control_from: number;
  stop_line: string;
};

export type CampaignPreview = {
  segment: number;
  no_consent: number;
  no_dialog: number;
  recipients: number;
  control: number;
  approval: boolean;
  ab: boolean;
};

export type CampaignVariant = {
  variant: string;
  sent: number;
  delivered: string | null;
  read: string | null;
  replied: string | null;
  conversion: string | null;
  revenue: string;
  revenue_per_message: string | null;
};

export type CampaignResults = {
  recipients: number;
  control: number;
  pending: number;
  sent: number;
  lost?: number; // номер принял, а клиент не получил (T62)
  skipped: number;
  delivered: string | null;
  read: string | null;
  replied: string | null;
  conversion: string | null;
  revenue: string;
  revenue_per_message: string | null;
  unsubscribed: string | null;
  control_conversion: string | null;
  effect: string | null;
  variants: CampaignVariant[];
};

export type Campaign = {
  id: number;
  name: string;
  // Черновик по событию 1С (S102): вид автосообщения; пусто — собрал человек.
  origin: string;
  segment: string;
  city: string;
  product_id: number | null;
  product: string;
  group: string;
  group_without: string;
  channel_id: number;
  channel: string;
  // Включено, а номер не отправляет: отправку сняли, номер на паузе или отключён.
  held?: boolean;
  text: string;
  text_b: string;
  subject: string;
  channel_kind: string;
  status: string;
  size: number;
  control_size: number;
  sent: number;
  created_by: string;
  created_at: string;
  updated_at: string;
  approved_by: string;
  // РОП вернул кампанию автору: причина стоит до нового запуска (D-258).
  return_note?: string;
  started_at: string | null;
  finished_at: string | null;
  actions: string[];
  results?: CampaignResults | null;
};

export type CampaignList = { items: Campaign[]; counts: Record<string, number> };

export type AutoMessage = {
  kind: string;
  enabled: boolean;
  text: string;
  channel_id: number | null;
  channel: string;
  // Включено, а номер не отправляет: отправку сняли, номер на паузе или отключён.
  held?: boolean;
  ads: boolean;
  fields: string[];
  sent: number;
  lost?: number;
  skipped: number;
  last_sent_at: string | null;
  // Черновики кампаний по событию за 30 дней (S102); у автосообщений — null.
  drafts: number | null;
  updated_by: string;
  // Пусто — текст по умолчанию, его ещё никто не правил.
  updated_at: string | null;
};

export type AutoMessageList = { items: AutoMessage[]; days: number; can_work: boolean };

// Цепочка шагов (S103): действие шага и ветки «иначе».
export type ChainAction = { do: string; text: string; to?: string };
export type ChainStep = ChainAction & { day: number; if: string; else?: ChainAction };

export type CampaignChain = {
  id: number;
  name: string;
  trigger: string;
  channel_id: number | null;
  channel: string;
  // Включено, а номер не отправляет: отправку сняли, номер на паузе или отключён.
  held?: boolean;
  steps: ChainStep[];
  enabled: boolean;
  runs: Record<string, number>;
  updated_by: string;
  updated_at: string;
};

export type ChainDraft = {
  name: string;
  trigger: string;
  steps: ChainStep[];
  channel_id?: number | null;
  enabled?: boolean;
};

export type ChainList = { items: CampaignChain[]; sample: ChainDraft; can_work: boolean };

export type LoginAlert = {
  email: string;
  failures: number;
  addresses: number;
  last_at: string;
  locked: boolean;
  held?: boolean; // адрес закрыт на 15 минут (D-362)
};

export type LoginAlerts = { items: LoginAlert[]; limit: number; window: number; hours: number };

// Заявка на образцы (S44). Цен нет: заявку видит склад.
export type SampleLine = {
  product_id: number;
  name: string;
  quantity: string;
  unit: string;
  // Склад: этого образца нет.
  missing?: boolean;
};

export type SampleRequest = {
  id: number;
  status: "requested" | "issued" | "done" | "cancelled";
  client: { id: number; name: string };
  deal_id: number | null;
  owner: string;
  note: string;
  tech_note: string;
  result: string;
  result_note: string;
  created_at: string;
  issued_at: string | null;
  done_at: string | null;
  // До этого дня менеджер узнаёт отзыв. Есть у заявки, которую склад выдал.
  feedback_due?: string | null;
  deal_closed?: boolean;
  lines: SampleLine[];
};

export type SamplePage = {
  items: SampleRequest[];
  counts: Record<string, number>;
  total: number;
};

// Претензия (S45): этап — этап сделки воронки «Рекламация». Цен нет: её видит склад.
export type Claim = {
  id: number;
  status: "accepted" | "check" | "decision" | "execution" | "closed";
  client: { id: number; name: string };
  deal_id: number;
  owner: string;
  order_id: number | null;
  order_open: boolean;
  product: { id: number; name: string } | null;
  batch: string;
  problem: string;
  photos: { id: number; name: string }[];
  check_note: string;
  checked_at: string | null;
  decision: string;
  source: string;
  decision_note: string;
  decided_at: string | null;
  execution_note: string;
  executed_at: string | null;
  // Менеджер сообщил клиенту решение. to_tell — клиент его ещё не знает: сообщает тот, кто
  // смотрит (me), или менеджер претензии (manager).
  told_at: string | null;
  to_tell: "" | "me" | "manager";
  created_at: string;
  due_at: string;
  late: boolean;
};

export type ClaimPage = {
  items: Claim[];
  counts: Record<string, number>;
  // Сколько претензий ждут шага того, кто смотрит: только представления, где такие есть.
  waits: Record<string, number>;
  total: number;
};

// Поиск компаний (S78).
export type ProspectRules = {
  cities: string;
  rubrics: string;
  min_rating: number | null;
  min_reviews: number;
  min_followers: number;
  max_branches: number | null;
  need_whatsapp: boolean;
  note: string;
};

export type ProspectHistory = {
  version: number;
  created_at: string;
  rules: ProspectRules;
  found: number;
  fit: number;
  in_base: number;
  sent: number;
  answered: number;
  ordered: number;
};

export type ProspectCriteria = {
  id: number;
  name: string;
  version: number | null;
  rules: ProspectRules | null;
  count: number;
  history?: ProspectHistory[];
};

export type ProspectSetup = {
  criteria: ProspectCriteria[];
  channels: { id: number; title: string; limit: number; used: number }[];
  can_manage: boolean;
  can_touch: boolean;
  reasons: string[];
  name_mark: string;
};

export type Prospect = {
  id: number;
  name: string;
  city: string;
  rubric: string;
  phone: string;
  whatsapp: string;
  instagram: string;
  email: string;
  site: string;
  address: string;
  rating: number | null;
  reviews: number | null;
  followers: number | null;
  branches: number | null;
  score: number;
  fit: boolean;
  reasons: string[];
  state: "new" | "in_base" | "sent" | "rejected";
  version: number | null;
  client_id: number | null;
  client: string;
  dialog_id: number | null;
  touched_by: string;
  touched_at: string | null;
  // Чем кончилось первое касание (T62, круг 77). Касания не было — пусто.
  outcome: "" | "silent" | "answered" | "ordered";
};

export type ProspectPage = { items: Prospect[]; total: number };

// Акт сверки клиента (A-031): задание коннектору 1С и итог.
export type ClientAct = {
  id: number;
  start: string;
  end: string;
  status: "queued" | "taken" | "done" | "failed";
  number: string;
  error: string;
  created_at: string;
  done_at: string | null;
  fresh?: boolean; // ответ 1С пришёл, а тот, кто просил акт, его ещё не видел (T62)
  buyer?: string; // юрлицо акта, если у клиента их 2 и больше (D-331)
};

// Продажи 1С клиента за всё время (S06).
export type HistoryLine = { product: string; quantity: string; unit: string };
export type HistoryYear = { year: number; sales: number; returns: number; sum: string };
export type ClientHistory = {
  linked: boolean; // у карточки есть покупатель 1С
  years: HistoryYear[];
  count: number;
  rows: {
    id: number;
    kind: "sale" | "return";
    day: string;
    number: string;
    total: string;
    lines: HistoryLine[];
  }[];
  more: boolean;
};

// Оплата отгрузки (T32, D-168): заказ CRM или накладная 1С без заказа.
export type PayCheck = {
  id: number;
  day: string;
  order_id: number | null;
  // Сотрудник откроет этот заказ. Иначе номер — текст, а не ссылка.
  order_open: boolean;
  number: string;
  client_id: number | null;
  client: string;
  total: string;
  state: string;
  method: string;
  source: string;
  wait_until: string | null;
  note: string;
  onec_paid: string;
  // Возврат товара по накладной (T78): клиент за него не платит.
  returned?: string;
  hint: string;
  owner: string;
  checked_by: string;
  checked_at: string | null;
  carried: boolean;
  // Товар вернули весь, денег не было: отмечать нечего (D-317).
  nothing_due?: boolean;
};

export type PayChecks = {
  day: string;
  scope: string;
  counts: { new: number; due: number; waiting: number; unpaid: number; paid: number };
  rows: PayCheck[];
};

// Окно заказа (T35): отметка проверки оплат и оплаты 1С, которые CRM нашла для заказа.
export type OnecPay = {
  kind: string;
  number: string;
  day: string;
  total: string;
  currency: string;
};
export type OrderPay = { check: PayCheck | null; payments: OnecPay[] };
