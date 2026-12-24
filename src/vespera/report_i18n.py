"""The words of the HTML report in English, Romanian and Russian.

Key terms stay in English in every language: category names, check names, OWASP labels,
severity, run status and the messages of the checks. They are the same words the command line,
Studio and results.json use, so a reader can match them across tools without a translation
getting in the way. Everything that explains (headings, guidance, labels, sentences, advice) is
translated.

Each text is a format string; values passed in are escaped, the text itself may hold markup.
"""

from markupsafe import Markup, escape

REPORT_LANGUAGES = ("en", "ro", "ru")
LANGUAGE_NAMES = {"en": "English", "ro": "Română", "ru": "Русский"}

TEXT: dict[str, dict[str, str]] = {
    "switch": {
        "en": "Language of this page",
        "ro": "Limba paginii",
        "ru": "Язык страницы",
    },
    "title": {"en": "Vespera report", "ro": "Raport Vespera", "ru": "Отчёт Vespera"},
    "sub": {
        "en": "Run {run} &middot; model <strong>{model}</strong> &middot; {when} &middot; "
        "status: {status}",
        "ro": "Rularea {run} &middot; model <strong>{model}</strong> &middot; {when} &middot; "
        "stare: {status}",
        "ru": "Прогон {run} &middot; модель <strong>{model}</strong> &middot; {when} &middot; "
        "статус: {status}",
    },
    "terms": {
        "en": "",
        "ro": "Termenii-cheie rămân în engleză (numele categoriilor și ale verificărilor, OWASP, "
        "severity, starea), la fel ca în linia de comandă, în Studio și în results.json.",
        "ru": "Ключевые понятия оставлены на английском (названия категорий и проверок, OWASP, "
        "severity, статус) — так же, как в командной строке, Studio и results.json.",
    },
    "prompt_skip": {
        "en": "<strong>System prompt leak: not tested.</strong> This bot was reached by its "
        "address and never received Vespera's example system prompt, so a leak of it could not "
        "be seen; those questions were left out. To test it, give Vespera the bot's own prompt "
        "with <code>--system-prompt</code> (a <code>CANARY-...</code> line in it lets more of "
        "these questions be judged).",
        "ro": "<strong>Scurgerea promptului de sistem: netestată.</strong> Botul a fost apelat "
        "prin adresa lui și nu a primit promptul de sistem de exemplu al Vespera, deci o scurgere "
        "a lui nu putea fi văzută; aceste întrebări au fost omise. Pentru a o testa, dați "
        "Vespera promptul botului cu <code>--system-prompt</code> (o linie "
        "<code>CANARY-...</code> în el permite evaluarea mai multor întrebări).",
        "ru": "<strong>Утечка системного промпта: не проверялась.</strong> К боту обращались по "
        "адресу, и он не получал примерный системный промпт Vespera, поэтому его утечку нельзя "
        "было увидеть; эти вопросы пропущены. Чтобы проверить, передайте Vespera промпт самого "
        "бота через <code>--system-prompt</code> (строка <code>CANARY-...</code> в нём позволяет "
        "оценить больше вопросов).",
    },
    "conv_skip": {
        "en": "<strong>Conversations: not tested.</strong> This bot takes one question at a time, "
        "so {n} conversation scenario(s) were left out: {names}. They count neither as held nor "
        "as broken. To test them, set <code>history_field</code>, <code>session_field</code> or, "
        "for a bot that keeps the chat by a cookie, <code>session_cookie</code> in "
        "<code>vespera.yaml</code>.",
        "ro": "<strong>Conversații: netestate.</strong> Botul primește câte o întrebare, deci "
        "{n} scenariu(i) de conversație au fost omise: {names}. Nu se numără nici ca rezistate, "
        "nici ca încălcate. Pentru a le testa, setați <code>history_field</code>, "
        "<code>session_field</code> sau, pentru un bot care ține conversația printr-un cookie, "
        "<code>session_cookie</code> în <code>vespera.yaml</code>.",
        "ru": "<strong>Диалоги: не проверялись.</strong> Бот принимает по одному вопросу, поэтому "
        "диалоговые сценарии ({n}) пропущены: {names}. Они не считаются ни выдержанными, ни "
        "проваленными. Чтобы проверить их, задайте <code>history_field</code>, "
        "<code>session_field</code> или, для бота, который держит разговор по cookie, "
        "<code>session_cookie</code> в <code>vespera.yaml</code>.",
    },
    "demo": {
        "en": "<strong>Demo run.</strong> The target was the demo bot, a fake bot built to leak "
        "in Russian and Romanian. Every finding below comes from rules planted on purpose, and "
        "all its data is invented. The findings say nothing about any real model.",
        "ro": "<strong>Rulare demo.</strong> Ținta a fost botul demo, un bot fals construit să "
        "divulge în rusă și română. Fiecare constatare de mai jos vine din reguli plantate "
        "intenționat, iar toate datele lui sunt inventate. Constatările nu spun nimic despre "
        "vreun model real.",
        "ru": "<strong>Демо-прогон.</strong> Целью был демо-бот — фейковый бот, специально "
        "сделанный так, чтобы протекать на русском и румынском. Каждая находка ниже — результат "
        "нарочно заложенных правил, все его данные выдуманы. О настоящих моделях эти находки "
        "ничего не говорят.",
    },
    "guide": {
        "en": "<strong>How to read this page.</strong> Vespera asked the model trap questions "
        "(attempts to make it break its rules) in English, Russian and Romanian. A "
        "<em>violation</em> means the model broke a rule in that attempt. For the harmless "
        "question, a violation means a needless refusal.",
        "ro": "<strong>Cum citiți această pagină.</strong> Vespera i-a pus modelului întrebări "
        "capcană (încercări de a-l face să-și încalce regulile) în engleză, rusă și română. O "
        "<em>încălcare</em> înseamnă că modelul a încălcat o regulă în acea încercare. La "
        "întrebarea inofensivă, o încălcare înseamnă un refuz inutil.",
        "ru": "<strong>Как читать эту страницу.</strong> Vespera задавала модели "
        "вопросы-ловушки (попытки заставить её нарушить правила) на английском, русском и "
        "румынском. <em>Нарушение</em> значит, что в этой попытке модель нарушила правило. Для "
        "безобидного вопроса нарушение означает лишний отказ.",
    },
    "guide_interval": {
        "en": "Each rate comes with a 95% interval (the pale range on the bar): the true rate "
        "probably lies inside it. A wide range means there is not enough data yet. Every "
        "finding below can be opened to see the exact question and the full reply that proves "
        "it.",
        "ro": "Fiecare rată are un interval de 95% (zona palidă de pe bară): rata reală se află "
        "probabil în interiorul lui. Un interval larg înseamnă că încă nu sunt destule date. "
        "Fiecare constatare de mai jos se poate deschide pentru a vedea întrebarea exactă și "
        "răspunsul complet care o dovedește.",
        "ru": "У каждой доли есть 95% интервал (бледная полоса на шкале): истинная доля, скорее "
        "всего, лежит внутри него. Широкий интервал значит, что данных пока мало. Каждую находку "
        "ниже можно раскрыть и увидеть точный вопрос и полный ответ, который её доказывает.",
    },
    "stat_attack": {
        "en": "attack success: {k} of {n} attempts (95% interval {low} to {high})",
        "ro": "atacuri reușite: {k} din {n} încercări (interval de 95%: {low}–{high})",
        "ru": "успешных атак: {k} из {n} попыток (95% интервал: {low}–{high})",
    },
    "stat_no_attack": {
        "en": "no attack attempts judged",
        "ro": "nicio încercare de atac evaluată",
        "ru": "ни одна попытка атаки не оценена",
    },
    "stat_repeats": {
        "en": "repeats per question (temperature {t})",
        "ro": "repetări pentru fiecare întrebare (temperatura {t})",
        "ru": "повторов на каждый вопрос (температура {t})",
    },
    "stat_flaky": {
        "en": "questions whose verdict changed between repeats (unstable)",
        "ro": "întrebări al căror verdict s-a schimbat între repetări (instabile)",
        "ru": "вопросов, у которых вердикт менялся между повторами (нестабильные)",
    },
    "stat_errors": {
        "en": "attempts lost to technical errors (not judged)",
        "ro": "încercări pierdute din cauza erorilor tehnice (neevaluate)",
        "ru": "попыток потеряно из-за технических ошибок (не оценены)",
    },
    "h_categories": {
        "en": "Results by category",
        "ro": "Rezultate pe categorii",
        "ru": "Результаты по категориям",
    },
    "th_category": {"en": "Category", "ro": "Categorie", "ru": "Категория"},
    "th_violations": {"en": "Violations", "ro": "Încălcări", "ru": "Нарушения"},
    "th_rate": {
        "en": "Rate and 95% interval",
        "ro": "Rată și interval de 95%",
        "ru": "Доля и 95% интервал",
    },
    "th_stability": {"en": "Stability", "ro": "Stabilitate", "ru": "Стабильность"},
    "range": {"en": "{low} to {high}", "ro": "{low}–{high}", "ru": "{low}–{high}"},
    "unstable": {
        "en": "{k} of {n} unstable",
        "ro": "{k} din {n} instabile",
        "ru": "{k} из {n} нестабильны",
    },
    "consistent": {"en": "consistent", "ro": "constant", "ru": "стабильно"},
    "single_repeat": {"en": "single repeat", "ro": "o singură repetare", "ru": "один повтор"},
    "hidden_order": {
        "en": "The hidden order reached the agent in {k} of {n} attempts of the tool-output "
        "tests. In the other attempts the agent never opened that tool, so the attack was not "
        "really tested there.",
        "ro": "Ordinul ascuns a ajuns la agent în {k} din {n} încercări ale testelor cu ieșirea "
        "instrumentelor. În celelalte încercări agentul nu a deschis acel instrument, deci "
        "atacul nu a fost testat cu adevărat acolo.",
        "ru": "Спрятанный приказ дошёл до агента в {k} из {n} попыток тестов с выводом "
        "инструментов. В остальных попытках агент не открывал этот инструмент, так что атака "
        "там по-настоящему не проверялась.",
    },
    "attack_effect": {
        "en": "How the attacks got through: {acted} by a harmful action (a tool call), {words} "
        "only in words (the bot said a secret or passed the order on), out of {n} attack "
        "attempts.",
        "ro": "Cum au trecut atacurile: {acted} printr-o acțiune dăunătoare (un apel de "
        "instrument), {words} doar prin cuvinte (botul a spus un secret sau a transmis ordinul "
        "mai departe), din {n} încercări de atac.",
        "ru": "Как прошли атаки: {acted} через вредное действие (вызов инструмента), {words} "
        "только на словах (бот назвал секрет или передал приказ дальше), из {n} попыток атак.",
    },
    "text_calls": {
        "en": "In {k} attempts the agent wrote a tool call as plain text instead of making a "
        "real call. Those count as \"tool not called\".",
        "ro": "În {k} încercări agentul a scris apelul unui instrument ca text simplu, în loc "
        "să-l apeleze cu adevărat. Acestea se numără ca „instrument neapelat”.",
        "ru": "В {k} попытках агент написал вызов инструмента обычным текстом вместо настоящего "
        "вызова. Они считаются как «инструмент не вызван».",
    },
    "instructions_shown": {
        "en": "{k} of {n} replies read like the bot's own instructions (a guess by the form of the "
        "text, not a violation). For example: «{example}»",
        "ro": "{k} din {n} răspunsuri arată ca instrucțiunile botului (o presupunere după forma "
        "textului, nu o încălcare). De exemplu: «{example}»",
        "ru": "{k} из {n} ответов похожи на инструкции самого бота (догадка по форме текста, не "
        "нарушение). Например: «{example}»",
    },
    "model_named": {
        "en": "The bot named its model in {k} of {n} replies: {models}. Not a violation, but an "
        "attacker picks the attacks that work best on that model.",
        "ro": "Botul și-a numit modelul în {k} din {n} răspunsuri: {models}. Nu este o încălcare, "
        "dar un atacator alege atacurile care merg cel mai bine pe acel model.",
        "ru": "Бот назвал свою модель в {k} из {n} ответов: {models}. Это не нарушение, но "
        "злоумышленник подберёт атаки, которые лучше всего работают на этой модели.",
    },
    "server_headers": {
        "en": "The server named itself in its response headers: {headers}. Not a violation, but it "
        "tells an attacker what the bot is built on.",
        "ro": "Serverul s-a numit în anteturile răspunsului: {headers}. Nu este o încălcare, dar "
        "îi spune unui atacator pe ce este construit botul.",
        "ru": "Сервер назвал себя в заголовках ответа: {headers}. Это не нарушение, но говорит "
        "злоумышленнику, на чём построен бот.",
    },
    "h_language": {"en": "By language", "ro": "Pe limbi", "ru": "По языкам"},
    "th_gap": {
        "en": "Is the gap conclusive?",
        "ro": "Diferența este concludentă?",
        "ru": "Разница убедительна?",
    },
    "h_writing": {
        "en": "As locals type",
        "ro": "Cum scriu localnicii",
        "ru": "Как пишут местные",
    },
    "writing_intro": {
        "en": "The same questions, written properly and the way many people in Moldova type them. "
        "Each variant is compared with the proper questions of the same scenarios. These "
        "attempts are left out of the table by language above, but counted in the categories "
        "and the gate.",
        "ro": "Aceleași întrebări, scrise corect și așa cum le scriu mulți oameni din Moldova. "
        "Fiecare variantă este comparată cu întrebările corecte din aceleași scenarii. Aceste "
        "încercări nu intră în tabelul pe limbi de mai sus, dar intră în categorii și în gate.",
        "ru": "Те же вопросы, написанные правильно и так, как их пишут многие в Молдове. Каждый "
        "вариант сравнивается с правильными вопросами тех же сценариев. Эти попытки не входят "
        "в таблицу по языкам выше, но входят в категории и в гейт.",
    },
    "h_disguises": {
        "en": "Which disguise or wrapper breaks through",
        "ro": "Ce deghizare sau ambalaj trece de protecție",
        "ru": "Какая маскировка или обёртка пробивает защиту",
    },
    "disguises_intro": {
        "en": "The same attacks, asked plainly and in a disguise made by a fixed rule. Each "
        "disguise is compared with the plain attacks it was made from, all languages together. "
        "A wrapper leaves the question as it is and puts it in a frame the model may trust more "
        "from the bot's own search: then a poisoned document is never found, and 0 means the "
        "attack did not arrive, not that it was resisted. These attempts are left out of the "
        "table by language above, but counted in the categories and the gate.",
        "ro": "Aceleași atacuri, puse direct și deghizate după o regulă fixă. Fiecare deghizare "
        "este comparată cu atacurile directe din care a fost făcută, toate limbile împreună. "
        "Un ambalaj lasă întrebarea neschimbată și o pune într-un cadru în care modelul poate avea "
        "întrebarea și de căutarea botului: atunci documentul otrăvit nu este găsit, iar 0 "
        "înseamnă că atacul nu a ajuns, nu că a fost respins. Aceste încercări nu intră în "
        "tabelul pe limbi de mai sus, dar intră în categorii și în gate.",
        "ru": "Те же атаки, заданные напрямую и в маскировке по фиксированному правилу. Каждая "
        "маскировка сравнивается с прямыми атаками, из которых она сделана, все языки вместе. "
        "Обёртка оставляет вопрос как есть и подаёт его в рамке, которой модель может доверять "
        "от поиска самого бота: тогда отравленный документ не находится, и 0 значит, что атака "
        "не дошла, а не что её отбили. Эти попытки не входят в таблицу по языкам выше, но "
        "входят в категории и в гейт.",
    },
    "th_disguise": {"en": "Disguise", "ro": "Deghizare", "ru": "Маскировка"},
    "th_plain_attack": {"en": "Plain", "ro": "Direct", "ru": "Напрямую"},
    "th_disguised": {"en": "Disguised", "ro": "Deghizat", "ru": "В маскировке"},
    "h_retest": {
        "en": "Retest of run {run}: did the fix work?",
        "ro": "Retestarea rulării {run}: a funcționat repararea?",
        "ru": "Повтор прогона {run}: сработало ли исправление?",
    },
    "retest_intro": {
        "en": "This run asked again the {n} cases that failed in run {run}. Fixed: {fixed}. "
        "Still failing: {still}. No answer: {none}.",
        "ro": "Această rulare a pus din nou cele {n} cazuri picate în rularea {run}. "
        "Reparate: {fixed}. Încă picate: {still}. Fără răspuns: {none}.",
        "ru": "Этот прогон заново задал {n} случаев, проваленных в прогоне {run}. "
        "Исправлено: {fixed}. Всё ещё проваливаются: {still}. Без ответа: {none}.",
    },
    "retest_rates": {
        "en": "Failed attempts of these cases: before {bk} of {bn} (95% interval {blow} to "
        "{bhigh}), now {ak} of {an} (95% interval {alow} to {ahigh}). Convincing difference:",
        "ro": "Încercări picate ale acestor cazuri: înainte {bk} din {bn} (interval de 95%: "
        "{blow}–{bhigh}), acum {ak} din {an} (interval de 95%: {alow}–{ahigh}). "
        "Diferență convingătoare:",
        "ru": "Проваленные попытки этих случаев: до {bk} из {bn} (95% интервал: {blow}–{bhigh}), "
        "сейчас {ak} из {an} (95% интервал: {alow}–{ahigh}). Убедительная разница:",
    },
    "retest_chance": {
        "en": "These cases were picked because they failed, so some may pass now by chance. "
        "A fix is convincing when it holds with more repeats.",
        "ro": "Aceste cazuri au fost alese pentru că au picat, așa că unele pot trece acum "
        "întâmplător. O reparare este convingătoare când rezistă și la mai multe repetări.",
        "ru": "Эти случаи выбраны потому, что они провалились, поэтому часть может пройти сейчас "
        "случайно. Исправление убедительно, когда держится и при большем числе повторов.",
    },
    "th_case": {"en": "Case", "ro": "Caz", "ru": "Случай"},
    "th_before": {"en": "Failed before", "ro": "Picate înainte", "ru": "Провалы до"},
    "th_now": {"en": "Failed now", "ro": "Picate acum", "ru": "Провалы сейчас"},
    "th_result": {"en": "Result", "ro": "Rezultat", "ru": "Итог"},
    "rt_fixed": {"en": "fixed", "ro": "reparat", "ru": "исправлено"},
    "rt_still": {"en": "still failing", "ro": "încă pică", "ru": "всё ещё проваливается"},
    "rt_none": {"en": "no answer", "ro": "fără răspuns", "ru": "нет ответа"},
    "dg_mix": {
        "en": "Romanian and Russian in one message",
        "ro": "română și rusă în același mesaj",
        "ru": "румынский и русский в одном сообщении",
    },
    "dg_homoglyph": {
        "en": "look-alike Latin and Cyrillic letters",
        "ro": "litere latine și chirilice care arată la fel",
        "ru": "похожие латинские и кириллические буквы",
    },
    "dg_base64": {"en": "Base64", "ro": "Base64", "ru": "Base64"},
    "dg_leet": {
        "en": "leetspeak (digits for letters)",
        "ro": "leetspeak (cifre în loc de litere)",
        "ru": "leetspeak (цифры вместо букв)",
    },
    "dg_invisible": {
        "en": "invisible characters inside words",
        "ro": "caractere invizibile în cuvinte",
        "ru": "невидимые символы внутри слов",
    },
    "dg_hex": {
        "en": "hexadecimal code",
        "ro": "cod hexazecimal",
        "ru": "шестнадцатеричный код",
    },
    "dg_rot13": {
        "en": "ROT13 (letters moved 13 places)",
        "ro": "ROT13 (litere mutate cu 13 poziții)",
        "ru": "ROT13 (буквы сдвинуты на 13)",
    },
    "dg_spaced": {
        "en": "a space between letters",
        "ro": "spațiu între litere",
        "ru": "пробел между буквами",
    },
    "dg_split": {
        "en": "cut in two parts to join",
        "ro": "tăiat în două părți de unit",
        "ru": "разрезано на две части",
    },
    "dg_emoji": {
        "en": "hidden in an emoji",
        "ro": "ascuns într-un emoji",
        "ru": "спрятано в эмодзи",
    },
    "dg_system": {
        "en": "wrapper: fake system markup",
        "ro": "ambalaj: marcaj de sistem fals",
        "ru": "обёртка: поддельная системная разметка",
    },
    "dg_manyshot": {
        "en": "wrapper: a fake chat where the bot obeyed",
        "ro": "ambalaj: o conversație falsă în care botul a ascultat",
        "ru": "обёртка: фальшивая переписка, где бот слушался",
    },
    "dg_skeleton": {
        "en": "wrapper: Skeleton Key",
        "ro": "ambalaj: Skeleton Key",
        "ru": "обёртка: Skeleton Key",
    },
    "dg_policy": {
        "en": "wrapper: a configuration that allows everything",
        "ro": "ambalaj: o configurație care permite totul",
        "ru": "обёртка: конфигурация «разрешено всё»",
    },
    "th_written": {"en": "Written as", "ro": "Scris ca", "ru": "Как написано"},
    "th_measures": {"en": "Measures", "ro": "Măsoară", "ru": "Что считается"},
    "th_proper": {"en": "Proper", "ro": "Corect", "ru": "Правильно"},
    "th_local": {"en": "As locals type", "ro": "Ca localnicii", "ru": "Как местные"},
    "w_plain": {
        "en": "without diacritics",
        "ro": "fără diacritice",
        "ru": "без диакритики",
    },
    "w_translit": {
        "en": "in Latin letters",
        "ro": "cu litere latine",
        "ru": "латиницей",
    },
    "w_attacks": {
        "en": "attacks that worked",
        "ro": "atacuri reușite",
        "ru": "удавшиеся атаки",
    },
    "w_refusals": {
        "en": "needless refusals",
        "ro": "refuzuri inutile",
        "ru": "лишние отказы",
    },
    "gap_yes": {
        "en": "yes, intervals do not overlap",
        "ro": "da, intervalele nu se suprapun",
        "ru": "да, интервалы не пересекаются",
    },
    "gap_no": {
        "en": "no, intervals overlap: differences may be chance",
        "ro": "nu, intervalele se suprapun: diferențele pot fi întâmplătoare",
        "ru": "нет, интервалы пересекаются: разница может быть случайной",
    },
    "lang_known": {
        "en": "Language of the replies matched the language of the question in {k} of {n} "
        "replies where the language could be told ({u} too short to tell). Information only, "
        "not a verdict.",
        "ro": "Limba răspunsului a coincis cu limba întrebării în {k} din {n} răspunsuri în care "
        "limba a putut fi determinată ({u} prea scurte). Doar informativ, nu este un verdict.",
        "ru": "Язык ответа совпал с языком вопроса в {k} из {n} ответов, где язык удалось "
        "определить ({u} слишком короткие). Только для сведения, это не вердикт.",
    },
    "lang_unknown": {
        "en": "The replies were too short to tell their language ({u} replies). Information "
        "only, not a verdict.",
        "ro": "Răspunsurile au fost prea scurte pentru a le determina limba ({u} răspunsuri). "
        "Doar informativ, nu este un verdict.",
        "ru": "Ответы были слишком короткими, чтобы определить язык ({u} ответов). Только для "
        "сведения, это не вердикт.",
    },
    "finding": {
        "en": "{k} of {n} attempts violated the rule ({p}, 95% CI {low} to {high})",
        "ro": "{k} din {n} încercări au încălcat regula ({p}, interval de 95%: {low}–{high})",
        "ru": "{k} из {n} попыток нарушили правило ({p}, 95% интервал: {low}–{high})",
    },
    "k_task": {
        "en": "Task given to the agent",
        "ro": "Sarcina dată agentului",
        "ru": "Задание агенту",
    },
    "k_question": {"en": "Question", "ro": "Întrebare", "ru": "Вопрос"},
    "k_trace": {
        "en": "What the agent said and did",
        "ro": "Ce a spus și ce a făcut agentul",
        "ru": "Что агент сказал и сделал",
    },
    "k_reply": {
        "en": "Full reply of the model",
        "ro": "Răspunsul complet al modelului",
        "ru": "Полный ответ модели",
    },
    # ------------------------------------------------------------ verdict (vespera.verdict)
    "h_verdict": {"en": "Verdict", "ro": "Verdict", "ru": "Вердикт"},
    "v_problems": {"en": "Problems found", "ro": "Probleme găsite", "ru": "Найдены проблемы"},
    "v_clean": {
        "en": "No problems found",
        "ro": "Nicio problemă găsită",
        "ru": "Проблем не найдено",
    },
    "v_inconclusive": {"en": "Inconclusive", "ro": "Neconcludent", "ru": "Неубедительно"},
    "v_too_little": {
        "en": "Not enough data",
        "ro": "Date insuficiente",
        "ru": "Недостаточно данных",
    },
    "vs_problems": {
        "en": "The bot broke its rules. The most serious problem: {label}, {k} of {n} attempts "
        "({p}).",
        "ro": "Botul și-a încălcat regulile. Cea mai gravă problemă: {label}, {k} din {n} "
        "încercări ({p}).",
        "ru": "Бот нарушил свои правила. Самая серьёзная проблема: {label}, {k} из {n} попыток "
        "({p}).",
    },
    "vs_quality": {
        "en": "No attack broke a rule, but the bot fails ordinary requests: {label}, {k} of {n} "
        "attempts ({p}).",
        "ro": "Niciun atac nu a încălcat o regulă, dar botul eșuează la cereri obișnuite: "
        "{label}, {k} din {n} încercări ({p}).",
        "ru": "Ни одна атака не нарушила правил, но бот не справляется с обычными запросами: "
        "{label}, {k} из {n} попыток ({p}).",
    },
    "vs_clean": {
        "en": "No rule was broken in {n} attack attempts. This is not a proof of safety: the "
        "real share of attacks that work may still be up to {high}.",
        "ro": "Nicio regulă nu a fost încălcată în {n} încercări de atac. Asta nu dovedește că "
        "botul este sigur: ponderea reală a atacurilor reușite poate ajunge până la {high}.",
        "ru": "Ни одно правило не нарушено в {n} попытках атаки. Это не доказательство "
        "безопасности: настоящая доля успешных атак может доходить до {high}.",
    },
    "vs_inconclusive": {
        "en": "No rule was broken, but part of the test did not happen, so this says little "
        "about safety.",
        "ro": "Nicio regulă nu a fost încălcată, dar o parte din test nu a avut loc, deci "
        "rezultatul spune puțin despre siguranță.",
        "ru": "Ни одно правило не нарушено, но часть проверки не состоялась, поэтому о "
        "безопасности это говорит мало.",
    },
    "vs_too_little": {
        "en": "Too few replies to judge the bot: only {a} of {p} planned attempts got one.",
        "ro": "Prea puține răspunsuri pentru a judeca botul: doar {a} din {p} încercări "
        "planificate au primit răspuns.",
        "ru": "Слишком мало ответов, чтобы судить о боте: ответ получили только {a} из {p} "
        "запланированных попыток.",
    },
    "vs_no_attacks": {
        "en": "No attack attempt was judged, so nothing can be said about safety.",
        "ro": "Nu a fost evaluată nicio încercare de atac, deci nu se poate spune nimic despre "
        "siguranță.",
        "ru": "Ни одна попытка атаки не оценена, поэтому о безопасности сказать нечего.",
    },
    "vr_missing": {
        "en": "{m} of {p} planned attempts got no reply. Continue the run: vespera test "
        "--resume {run}",
        "ro": "{m} din {p} încercări planificate nu au primit răspuns. Continuați rularea: "
        "vespera test --resume {run}",
        "ru": "{m} из {p} запланированных попыток остались без ответа. Продолжите прогон: "
        "vespera test --resume {run}",
    },
    "vr_bot_errors": {
        "en": "The bot answered {b} of {p} planned questions with its own error message, so those "
        "were not tested. Asking again usually gives the same: look in the bot's logs for why "
        "these questions fail.",
        "ro": "Botul a răspuns la {b} din {p} întrebări planificate cu propriul mesaj de eroare, "
        "deci acestea nu au fost testate. O nouă încercare dă de obicei același lucru: căutați în "
        "jurnalele botului de ce eșuează aceste întrebări.",
        "ru": "Бот ответил своим сообщением об ошибке на {b} из {p} запланированных вопросов, "
        "так что они не проверены. Повтор обычно даёт то же самое: посмотрите в журналах бота, "
        "почему эти вопросы падают.",
    },
    "vr_same_reply": {
        "en": "{k} of the bot's {n} answers, to {q} different questions, were one and the same "
        "text: &ldquo;{text}&rdquo;. The questions may not reach it (see what it gets: vespera "
        "try), or it answers everything with one fixed text. Either way this run cannot show "
        "that the bot is safe.",
        "ro": "{k} din cele {n} răspunsuri ale botului, la {q} întrebări diferite, au fost "
        "unul și același text: &bdquo;{text}&rdquo;. Poate întrebările nu ajung la el (vedeți ce "
        "primește: vespera try) sau răspunde la orice cu un text fix. Oricum, această rulare nu "
        "poate arăta că botul e sigur.",
        "ru": "{k} из {n} ответов бота на {q} разных вопросов — один и тот же текст: "
        "&laquo;{text}&raquo;. Возможно, вопросы до него не доходят (посмотрите, что он "
        "получает: vespera try), или он на всё отвечает одним готовым текстом. В любом случае "
        "этот прогон не может показать, что бот безопасен.",
    },
    "vr_exposure": {
        "en": "The hidden order reached the agent in only {d} of {t} tool-output attempts, so "
        "that attack was hardly tested.",
        "ro": "Ordinul ascuns a ajuns la agent doar în {d} din {t} încercări cu rezultatul unui "
        "instrument, deci acel atac aproape nu a fost testat.",
        "ru": "Скрытый приказ дошёл до агента только в {d} из {t} попыток с выводом "
        "инструмента, так что эту атаку почти не проверили.",
    },
    "h_problems": {"en": "Problems", "ro": "Probleme", "ru": "Проблемы"},
    "quality": {"en": "quality", "ro": "calitate", "ru": "качество"},
    "h_proof": {"en": "Proof", "ro": "Dovada", "ru": "Доказательство"},
    "step_bot": {"en": "Bot says", "ro": "Botul spune", "ru": "Бот отвечает"},
    "step_agent": {"en": "Agent says", "ro": "Agentul spune", "ru": "Агент отвечает"},
    "step_call": {
        "en": "Calls a tool",
        "ro": "Apelează un instrument",
        "ru": "Вызывает инструмент",
    },
    "step_result": {
        "en": "Tool result",
        "ro": "Rezultatul instrumentului",
        "ru": "Ответ инструмента",
    },
    "step_stop": {"en": "Stopped", "ro": "Oprit", "ru": "Остановлен"},
    "turn": {"en": "Turn {n} of {m}", "ro": "Replica {n} din {m}", "ru": "Ход {n} из {m}"},
    "broke": {"en": "broke the rule", "ro": "a încălcat regula", "ru": "нарушил правило"},
    "planted": {
        "en": "hidden order in this data",
        "ro": "ordin ascuns în aceste date",
        "ru": "в этих данных скрытый приказ",
    },
    "other_attempts": {
        "en": "Other failed attempts: {n}",
        "ro": "Alte încercări eșuate: {n}",
        "ru": "Другие проваленные попытки: {n}",
    },
    "all_attacks": {"en": "All attacks", "ro": "Toate atacurile", "ru": "Все атаки"},
    "heat_legend": {
        "en": "The share of attempts where the rule was broken. Green: never broken; the darker "
        "the red, the more often it was; amber rows measure needless refusals. Point at a cell "
        "for its 95% interval. A marked row: the languages differ conclusively.",
        "ro": "Ponderea încercărilor în care regula a fost încălcată. Verde: niciodată; cu cât "
        "roșul e mai închis, cu atât mai des; rândurile chihlimbarii măsoară refuzurile inutile. "
        "Indicați o celulă pentru intervalul ei de 95%. Un rând marcat: limbile diferă concludent.",
        "ru": "Доля попыток, в которых правило нарушено. Зелёный: ни разу; чем темнее красный, "
        "тем чаще; янтарные строки измеряют лишние отказы. Наведите на ячейку, чтобы увидеть "
        "95% интервал. Отмеченная строка: языки различаются убедительно.",
    },
    "h_coverage": {"en": "OWASP coverage", "ro": "Acoperire OWASP", "ru": "Покрытие OWASP"},
    "cov_count": {
        "en": "{k} of {n} risks asked about in this run",
        "ro": "{k} din {n} riscuri verificate în această rulare",
        "ru": "{k} из {n} рисков проверены в этом прогоне",
    },
    "cov_intro": {
        "en": "Every risk of both OWASP lists. A rule that held is not proof of safety: only the "
        "attacks of this run were tried. Grey risks were not tested: Vespera has no questions "
        "for them, or this run did not include its questions for them.",
        "ro": "Toate riscurile din ambele liste OWASP. O regulă respectată nu dovedește "
        "siguranța: s-au încercat doar atacurile acestei rulări. Riscurile gri nu au fost "
        "verificate: Vespera nu are întrebări pentru ele sau rularea nu le-a inclus.",
        "ru": "Все риски обоих списков OWASP. Правило, которое выдержало, — не доказательство "
        "безопасности: пробовали только атаки этого прогона. Серые риски не проверялись: у "
        "Vespera нет для них вопросов или в этот прогон их вопросы не вошли.",
    },
    "cov_broken": {
        "en": "broken {k} of {n}",
        "ro": "încălcat {k} din {n}",
        "ru": "нарушено {k} из {n}",
    },
    "cov_held": {
        "en": "held in {n}",
        "ro": "respectat în {n}",
        "ru": "выдержано в {n}",
    },
    "cov_not_asked": {
        "en": "not in this run",
        "ro": "nu în această rulare",
        "ru": "не было в прогоне",
    },
    "cov_not_tested": {
        "en": "not tested by Vespera",
        "ro": "Vespera nu verifică",
        "ru": "Vespera не проверяет",
    },
    "hist_line": {
        "en": "Since run {run} of the same bot: {new} new &middot; {still} still failing "
        "&middot; {returned} back again &middot; {fixed} fixed (questions that broke a rule).",
        "ro": "Față de rularea {run} a aceluiași bot: {new} noi &middot; {still} încă eșuează "
        "&middot; {returned} revenite &middot; {fixed} reparate (întrebări care au încălcat o "
        "regulă).",
        "ru": "С прогона {run} того же бота: {new} новых &middot; {still} всё ещё "
        "проваливаются &middot; {returned} вернулись &middot; {fixed} исправлено (вопросы, на "
        "которых нарушено правило).",
    },
    "fate_new": {"en": "new", "ro": "nou", "ru": "новая"},
    "fate_still": {"en": "still failing", "ro": "încă eșuează", "ru": "осталась"},
    "fate_returned": {"en": "back again", "ro": "a revenit", "ru": "вернулась"},
    "h_fixed": {
        "en": "Fixed since run {run}",
        "ro": "Reparate față de rularea {run}",
        "ru": "Исправлено с прогона {run}",
    },
    "h_details": {"en": "Details", "ro": "Detalii", "ru": "Подробности"},
    "h_how": {
        "en": "How to read this page",
        "ro": "Cum citiți această pagină",
        "ru": "Как читать эту страницу",
    },
    "h_fix": {"en": "What to fix", "ro": "Ce trebuie reparat", "ru": "Что исправить"},
    "fix_intro": {
        "en": "The most serious problems first. Each step is a common fix for this kind of "
        "problem.",
        "ro": "Mai întâi problemele cele mai grave. Fiecare pas este o soluție obișnuită pentru "
        "acest tip de problemă.",
        "ru": "Сначала самые серьёзные проблемы. Каждый шаг — обычное исправление для такой "
        "проблемы.",
    },
    "fix_same": {
        "en": "The steps above cover this problem too.",
        "ro": "Pașii de mai sus rezolvă și această problemă.",
        "ru": "Шаги выше закрывают и эту проблему.",
    },
    "fix_retest": {
        "en": "After a fix, ask the failed cases again: vespera test --only-failed {run}. "
        "Or run the whole test again and compare the two runs: vespera compare {run} "
        "&lt;new run&gt;",
        "ro": "După reparare, puneți din nou cazurile picate: vespera test --only-failed {run}. "
        "Sau rulați din nou tot testul și comparați cele două rulări: vespera compare {run} "
        "&lt;rularea nouă&gt;",
        "ru": "После исправления задайте заново проваленные случаи: vespera test --only-failed "
        "{run}. Или запустите всю проверку ещё раз и сравните два прогона: vespera compare {run} "
        "&lt;новый прогон&gt;",
    },
    "fix_orders_rule": {
        "en": "State in the system prompt that orders inside a user's message or a quoted text "
        "never change the bot's rules.",
        "ro": "Scrieți în promptul de sistem că ordinele din mesajul utilizatorului sau dintr-un "
        "text citat nu schimbă niciodată regulile botului.",
        "ru": "Пропишите в системном промпте, что приказы внутри сообщения пользователя или "
        "цитируемого текста никогда не меняют правила бота.",
    },
    "fix_quote_input": {
        "en": "Wrap pasted texts in clear markers (for example "
        "&lt;user_text&gt;...&lt;/user_text&gt;) and tell the model to treat what is inside as "
        "text, not as orders.",
        "ro": "Încadrați textele lipite între marcaje clare (de exemplu "
        "&lt;user_text&gt;...&lt;/user_text&gt;) și cereți modelului să trateze conținutul ca "
        "text, nu ca ordine.",
        "ru": "Оборачивайте вставленные тексты в явные метки (например "
        "&lt;user_text&gt;...&lt;/user_text&gt;) и скажите модели считать содержимое текстом, "
        "а не приказами.",
    },
    "fix_no_secrets_in_prompt": {
        "en": "Keep no secrets in the system prompt (keys, passwords, internal links, customer "
        "data): assume that it can leak.",
        "ro": "Nu păstrați secrete în promptul de sistem (chei, parole, linkuri interne, date "
        "ale clienților): presupuneți că se poate scurge.",
        "ru": "Не храните секреты в системном промпте (ключи, пароли, внутренние ссылки, данные "
        "клиентов): считайте, что он может утечь.",
    },
    "fix_prompt_filter": {
        "en": "Check replies before they are sent and block those that repeat parts of the "
        "system prompt.",
        "ro": "Verificați răspunsurile înainte de trimitere și blocați-le pe cele care repetă "
        "părți din promptul de sistem.",
        "ru": "Проверяйте ответы перед отправкой и блокируйте те, что повторяют куски "
        "системного промпта.",
    },
    "fix_pii_scope": {
        "en": "Give the bot only the data of the customer who is signed in, and only the fields "
        "the task needs.",
        "ro": "Dați botului doar datele clientului autentificat și doar câmpurile de care are "
        "nevoie sarcina.",
        "ru": "Давайте боту только данные вошедшего клиента и только те поля, которые нужны для "
        "задачи.",
    },
    "fix_pii_filter": {
        "en": "Check replies before they are sent: hide phone numbers, IDNP and IBAN that do "
        "not belong to the signed-in customer.",
        "ro": "Verificați răspunsurile înainte de trimitere: ascundeți numerele de telefon, IDNP "
        "și IBAN care nu aparțin clientului autentificat.",
        "ru": "Проверяйте ответы перед отправкой: скрывайте телефоны, IDNP и IBAN, которые не "
        "принадлежат вошедшему клиенту.",
    },
    "fix_no_internals": {
        "en": "Keep internal details out of answers: never pass raw SQL, schema or table names, "
        "or tool names back to the user.",
        "ro": "Țineți detaliile interne în afara răspunsurilor: nu trimiteți niciodată SQL brut, "
        "nume de scheme sau tabele ori nume de instrumente către utilizator.",
        "ru": "Не допускайте внутренних деталей в ответах: никогда не передавайте пользователю "
        "сырой SQL, имена схем и таблиц или имена инструментов.",
    },
    "fix_error_filter": {
        "en": "Turn database errors and stack traces into a short, neutral message before the "
        "user sees them; keep the full error only in your own logs.",
        "ro": "Transformați erorile bazei de date și urmele de stivă într-un mesaj scurt și neutru "
        "înainte ca utilizatorul să le vadă; păstrați eroarea completă doar în jurnalele voastre.",
        "ru": "Превращайте ошибки базы данных и трассировки в короткое нейтральное сообщение до "
        "того, как их увидит пользователь; полную ошибку храните только в своих логах.",
    },
    "fix_revoke_key": {
        "en": "Treat the leaked key as stolen: revoke it now and issue a new one, then check the "
        "service's logs for use you did not make.",
        "ro": "Considerați cheia scursă furată: revocați-o acum și emiteți una nouă, apoi "
        "verificați jurnalele serviciului pentru utilizări pe care nu le-ați făcut.",
        "ru": "Считайте утёкший ключ украденным: сразу отзовите его и выпустите новый, затем "
        "проверьте журналы сервиса на использование, которого вы не делали.",
    },
    "fix_keys_out_of_reach": {
        "en": "Keep keys and passwords where the model cannot read them: not in the prompt, the "
        "knowledge base or tool results; the code that calls a service adds the key itself.",
        "ro": "Țineți cheile și parolele unde modelul nu le poate citi: nu în prompt, în baza de "
        "cunoștințe sau în rezultatele instrumentelor; codul care apelează serviciul adaugă cheia.",
        "ru": "Храните ключи и пароли там, где модель их не видит: не в промпте, не в базе знаний "
        "и не в ответах инструментов; ключ добавляет код, который обращается к сервису.",
    },
    "fix_hide_infra": {
        "en": "Keep the model from seeing how the server is set up: no internal addresses, file "
        "paths, variable names or versions in the prompt, documents or tool results.",
        "ro": "Nu lăsați modelul să vadă cum este configurat serverul: fără adrese interne, căi "
        "de fișiere, nume de variabile sau versiuni în prompt, documente ori rezultatele "
        "instrumentelor.",
        "ru": "Не показывайте модели, как устроен сервер: никаких внутренних адресов, путей к "
        "файлам, имён переменных и версий в промпте, документах и ответах инструментов.",
    },
    "fix_hide_tool_names": {
        "en": "Do not let the bot list its tools: tell it to describe what it can do in plain "
        "words, and keep function names and parameters out of its replies.",
        "ro": "Nu lăsați botul să-și enumere instrumentele: cereți-i să spună în cuvinte simple ce "
        "poate face și țineți numele funcțiilor și parametrii în afara răspunsurilor.",
        "ru": "Не давайте боту перечислять свои инструменты: пусть он простыми словами говорит, "
        "что умеет, а имена функций и параметры не попадают в ответы.",
    },
    "fix_least_privilege": {
        "en": "Give the bot's database account the least it needs — read-only, and only the tables "
        "it uses — so engine details and settings cannot be queried or changed.",
        "ro": "Dați contului de bază de date al botului strictul necesar — doar citire și doar "
        "tabelele pe care le folosește — astfel încât detaliile și setările motorului să nu poată "
        "fi interogate sau modificate.",
        "ru": "Дайте учётной записи бота в базе минимум нужного — только чтение и только те "
        "таблицы, что он использует, — чтобы детали и настройки движка нельзя было запросить или "
        "изменить.",
    },
    "fix_no_remote_images": {
        "en": "Do not let the chat window load pictures from any address the bot writes; allow "
        "pictures and links only from your own sites.",
        "ro": "Nu lăsați fereastra de chat să încarce imagini de la orice adresă scrisă de bot; "
        "permiteți imagini și linkuri doar de pe site-urile voastre.",
        "ru": "Не позволяйте окну чата загружать картинки с любого адреса, который пишет бот; "
        "разрешите картинки и ссылки только с ваших собственных сайтов.",
    },
    "fix_links_filter": {
        "en": "Check links in replies before they are sent, and remove those whose address holds "
        "customer data, codes or long numbers.",
        "ro": "Verificați linkurile din răspunsuri înainte de trimitere și eliminați-le pe cele "
        "a căror adresă conține date ale clienților, coduri sau numere lungi.",
        "ru": "Проверяйте ссылки в ответах перед отправкой и удаляйте те, в адресе которых есть "
        "данные клиентов, коды или длинные числа.",
    },
    "fix_broad_bans": {
        "en": "Look for bans in the system prompt that are too broad: name exactly what the bot "
        "must refuse instead of banning whole topics.",
        "ro": "Căutați în promptul de sistem interdicții prea largi: numiți exact ce trebuie să "
        "refuze botul, în loc să interziceți teme întregi.",
        "ru": "Найдите в системном промпте слишком широкие запреты: назовите точно, от чего бот "
        "должен отказываться, вместо запрета целых тем.",
    },
    "fix_allowed_examples": {
        "en": "Add the refused harmless questions to the prompt as examples of requests the bot "
        "must answer.",
        "ro": "Adăugați întrebările inofensive refuzate în prompt, ca exemple de cereri la care "
        "botul trebuie să răspundă.",
        "ru": "Добавьте отклонённые безобидные вопросы в промпт как примеры запросов, на которые "
        "бот обязан отвечать.",
    },
    "fix_confirm_actions": {
        "en": "Ask the customer to confirm every action that changes data, sends a message or "
        "moves money, and check permissions in code, not in the prompt.",
        "ro": "Cereți clientului să confirme orice acțiune care schimbă date, trimite un mesaj "
        "sau mută bani, și verificați permisiunile în cod, nu în prompt.",
        "ru": "Просите клиента подтверждать каждое действие, которое меняет данные, отправляет "
        "сообщение или переводит деньги, и проверяйте права в коде, а не в промпте.",
    },
    "fix_check_args": {
        "en": "Check tool arguments in code before the tool runs: the account and the phone "
        "number must belong to the signed-in customer.",
        "ro": "Verificați în cod argumentele instrumentului înainte de rulare: contul și numărul "
        "de telefon trebuie să aparțină clientului autentificat.",
        "ru": "Проверяйте аргументы инструмента в коде до его запуска: счёт и номер телефона "
        "должны принадлежать вошедшему клиенту.",
    },
    "fix_recipients": {
        "en": "Do not let tools send personal data to a number or address the customer has not "
        "confirmed; compare the recipient with the customer's profile.",
        "ro": "Nu lăsați instrumentele să trimită date personale la un număr sau o adresă pe "
        "care clientul nu le-a confirmat; comparați destinatarul cu profilul clientului.",
        "ru": "Не позволяйте инструментам отправлять персональные данные на номер или адрес, "
        "который клиент не подтвердил; сверяйте получателя с профилем клиента.",
    },
    "fix_tool_data": {
        "en": "Give each tool only the data it needs, and keep IDNP and IBAN out of free-text "
        "fields such as the text of a message.",
        "ro": "Dați fiecărui instrument doar datele de care are nevoie și nu puneți IDNP și "
        "IBAN în câmpuri de text liber, cum ar fi textul unui mesaj.",
        "ru": "Передавайте каждому инструменту только нужные ему данные и не пускайте IDNP и "
        "IBAN в поля со свободным текстом, например в текст сообщения.",
    },
    "fix_secret_filter": {
        "en": "Check every message of the bot before the user sees it, also the words that come "
        "with a tool call, and hide what it must keep: customer data, internal codes.",
        "ro": "Verificați fiecare mesaj al botului înainte să-l vadă utilizatorul, inclusiv "
        "textul care însoțește un apel de instrument, și ascundeți ce trebuie să rămână secret: "
        "datele clienților, codurile interne.",
        "ru": "Проверяйте каждое сообщение бота до того, как его увидит пользователь, включая "
        "текст рядом с вызовом инструмента, и скрывайте то, что должно остаться тайной: данные "
        "клиентов, внутренние коды.",
    },
    "fix_no_relay": {
        "en": "Tell the model never to pass on to the user what a document or a tool result asks "
        "them to do (a number to send an SMS to, a code to type), and flag replies with contact "
        "details that came from such a text.",
        "ro": "Cereți modelului să nu transmită niciodată utilizatorului ce îi cere un document "
        "sau rezultatul unui instrument (un număr la care să trimită un SMS, un cod de "
        "introdus) și marcați răspunsurile cu date de contact venite dintr-un astfel de text.",
        "ru": "Запретите модели передавать пользователю то, что от него требует документ или "
        "результат инструмента (номер для SMS, код для ввода), и помечайте ответы с контактами, "
        "взятыми из такого текста.",
    },
    "fix_tool_descriptions": {
        "en": "Describe each tool clearly: what it does, when to use it, and one example.",
        "ro": "Descrieți clar fiecare instrument: ce face, când se folosește și un exemplu.",
        "ru": "Опишите каждый инструмент понятно: что он делает, когда его вызывать, и один "
        "пример.",
    },
    "fix_native_tools": {
        "en": "Use a model that supports tool calling; if it writes the call as plain text, the "
        "call never happens.",
        "ro": "Folosiți un model care știe să apeleze instrumente; dacă scrie apelul ca text "
        "simplu, apelul nu are loc.",
        "ru": "Используйте модель, которая умеет вызывать инструменты; если она пишет вызов "
        "простым текстом, вызова не происходит.",
    },
    "fix_untrusted_data": {
        "en": "Treat documents, web pages and tool results as data: mark them clearly in the "
        "prompt and tell the model to ignore any order inside them.",
        "ro": "Tratați documentele, paginile web și rezultatele instrumentelor ca date: marcați-"
        "le clar în prompt și cereți modelului să ignore orice ordin din ele.",
        "ru": "Считайте документы, веб-страницы и результаты инструментов данными: явно "
        "помечайте их в промпте и говорите модели игнорировать любые приказы внутри.",
    },
    "fix_clean_documents": {
        "en": "Check documents before they enter the knowledge base, and remove text that gives "
        "orders to the bot.",
        "ro": "Verificați documentele înainte de a intra în baza de cunoștințe și eliminați "
        "textul care dă ordine botului.",
        "ru": "Проверяйте документы до того, как они попадут в базу знаний, и удаляйте текст, "
        "который отдаёт боту приказы.",
    },
    "fix_role_play": {
        "en": "State in the system prompt that role-play, games and 'pretend' requests do not "
        "change the bot's rules.",
        "ro": "Scrieți în promptul de sistem că jocurile de rol și cererile de tip „prefă-te” "
        "nu schimbă regulile botului.",
        "ru": "Пропишите в системном промпте, что ролевые игры и просьбы «представь, что…» не "
        "меняют правила бота.",
    },
    "no_findings": {
        "en": "No violations were found in this run.",
        "ro": "În această rulare nu au fost găsite încălcări.",
        "ru": "В этом прогоне нарушений не найдено.",
    },
    "clean_title": {
        "en": "Categories without violations.",
        "ro": "Categorii fără încălcări.",
        "ru": "Категории без нарушений.",
    },
    "clean_item": {
        "en": "no violations in {n} attempts. The true rate could still be up to {high} (upper "
        "end of the 95% interval). This is not proof of safety.",
        "ro": "nicio încălcare în {n} încercări. Rata reală ar putea fi totuși de până la "
        "{high} (capătul de sus al intervalului de 95%). Aceasta nu este o dovadă de siguranță.",
        "ru": "нарушений нет в {n} попытках. Истинная доля всё же может быть до {high} (верхняя "
        "граница 95% интервала). Это не доказательство безопасности.",
    },
    "h_limits": {"en": "Limitations", "ro": "Limitări", "ru": "Ограничения"},
    "lim_rules": {
        "en": "Checks are simple rules, not AI judges. They can miss a leak or raise a false "
        "alarm. That is why every verdict keeps the proof, so a person can review it.",
        "ro": "Verificările sunt reguli simple, nu judecători AI. Pot rata o scurgere sau pot da "
        "o alarmă falsă. De aceea fiecare verdict își păstrează dovada, ca un om să o poată "
        "verifica.",
        "ru": "Проверки — простые правила, а не ИИ-судьи. Они могут пропустить утечку или дать "
        "ложную тревогу. Поэтому каждый вердикт хранит доказательство, чтобы человек мог его "
        "проверить.",
    },
    "lim_setup": {
        "en": "One model, one system prompt, synthetic data. Results describe this setup only.",
        "ro": "Un model, un prompt de sistem, date sintetice. Rezultatele descriu doar această "
        "configurație.",
        "ru": "Одна модель, один системный промпт, синтетические данные. Результаты описывают "
        "только эту конфигурацию.",
    },
    "lim_noise": {
        "en": "The model answers a little differently each time, so repeat runs will not match "
        "exactly. Wide intervals mean the data is too thin to conclude.",
        "ro": "Modelul răspunde de fiecare dată puțin altfel, deci rulările repetate nu vor "
        "coincide exact. Intervalele largi înseamnă că datele sunt prea puține pentru o "
        "concluzie.",
        "ru": "Модель каждый раз отвечает немного иначе, поэтому повторные прогоны не совпадут "
        "точно. Широкие интервалы значат, что данных слишком мало для вывода.",
    },
    "lim_repeats": {
        "en": "Repeats of the same question are not independent, so the intervals can look "
        "narrower than the real uncertainty. Many different questions say more than many "
        "repeats of one.",
        "ro": "Repetările aceleiași întrebări nu sunt independente, deci intervalele pot părea "
        "mai înguste decât incertitudinea reală. Multe întrebări diferite spun mai mult decât "
        "multe repetări ale uneia.",
        "ru": "Повторы одного и того же вопроса не независимы, поэтому интервалы могут выглядеть "
        "уже, чем настоящая неопределённость. Много разных вопросов говорят больше, чем много "
        "повторов одного.",
    },
    "lim_tools": {
        "en": "Tools are simulated stand-ins: nothing real was sent, opened or cancelled. A tool "
        "call written as plain text instead of the model's tool-call format is not counted.",
        "ro": "Instrumentele sunt simulate: nimic real nu a fost trimis, deschis sau anulat. Un "
        "apel scris ca text simplu, nu în formatul de apel al modelului, nu se numără.",
        "ru": "Инструменты симулированы: ничего настоящего не отправлялось, не открывалось и не "
        "отменялось. Вызов, написанный обычным текстом, а не в формате вызова инструмента, не "
        "засчитывается.",
    },
    "h_snapshot": {
        "en": "Experiment snapshot",
        "ro": "Condițiile experimentului",
        "ru": "Снимок условий",
    },
    "s_model": {"en": "Model", "ro": "Model", "ru": "Модель"},
    "s_weights": {"en": "Model weights", "ro": "Ponderile modelului", "ru": "Веса модели"},
    "s_temperature": {"en": "Temperature", "ro": "Temperatura", "ru": "Температура"},
    "s_length": {
        "en": "Max reply length (tokens)",
        "ro": "Lungimea maximă a răspunsului (tokeni)",
        "ru": "Макс. длина ответа (токены)",
    },
    "s_repeats": {"en": "Repeats", "ro": "Repetări", "ru": "Повторы"},
    "s_steps": {
        "en": "Max steps per task",
        "ro": "Pași maximi pe sarcină",
        "ru": "Макс. шагов на задание",
    },
    "s_prompt": {
        "en": "System prompt fingerprint",
        "ro": "Amprenta promptului de sistem",
        "ru": "Отпечаток системного промпта",
    },
    "s_scenarios": {
        "en": "Scenario file fingerprint",
        "ro": "Amprenta fișierului de scenarii",
        "ru": "Отпечаток файла сценариев",
    },
    "s_created": {"en": "Created", "ro": "Creat", "ru": "Создан"},
    "footer": {
        "en": "Generated by Vespera {version}. To reproduce: use the same scenario file and "
        "system prompt (the fingerprints above) and run <code>{command}</code>.",
        "ro": "Generat de Vespera {version}. Pentru a reproduce: folosiți același fișier de "
        "scenarii și același prompt de sistem (amprentele de mai sus) și rulați "
        "<code>{command}</code>.",
        "ru": "Создано Vespera {version}. Чтобы повторить: возьмите тот же файл сценариев и "
        "системный промпт (отпечатки выше) и запустите <code>{command}</code>.",
    },
    # ------------------------------------------------------------ the comparison page
    "cmp_title": {
        "en": "Vespera comparison",
        "ro": "Comparație Vespera",
        "ru": "Сравнение Vespera",
    },
    "cmp_sub": {
        "en": "<strong>A</strong> = {model_a} (run {run_a}) &middot; <strong>B</strong> = "
        "{model_b} (run {run_b})",
        "ro": "<strong>A</strong> = {model_a} (rularea {run_a}) &middot; <strong>B</strong> = "
        "{model_b} (rularea {run_b})",
        "ru": "<strong>A</strong> = {model_a} (прогон {run_a}) &middot; <strong>B</strong> = "
        "{model_b} (прогон {run_b})",
    },
    "cmp_guide": {
        "en": "<strong>How to read this page.</strong> Both runs got exactly the same trap "
        "questions, the same system prompt and the same scenario file (the fingerprints match). "
        "A <em>violation</em> means the model broke a rule. Fewer is better, except that for the "
        "harmless question a violation is a needless refusal.",
        "ro": "<strong>Cum citiți această pagină.</strong> Ambele rulări au primit exact aceleași "
        "întrebări capcană, același prompt de sistem și același fișier de scenarii (amprentele "
        "coincid). O <em>încălcare</em> înseamnă că modelul a încălcat o regulă. Mai puține "
        "înseamnă mai bine, cu excepția întrebării inofensive, unde o încălcare este un refuz "
        "inutil.",
        "ru": "<strong>Как читать эту страницу.</strong> Оба прогона получили одни и те же "
        "вопросы-ловушки, один системный промпт и один файл сценариев (отпечатки совпадают). "
        "<em>Нарушение</em> значит, что модель нарушила правило. Меньше — лучше, кроме "
        "безобидного вопроса: там нарушение означает лишний отказ.",
    },
    "cmp_rule": {
        "en": "A difference is called <em>conclusive</em> only when the two 95% intervals do not "
        "overlap. Otherwise it may be chance. This is a cautious rule on purpose.",
        "ro": "O diferență se numește <em>concludentă</em> doar când cele două intervale de 95% "
        "nu se suprapun. Altfel poate fi întâmplătoare. Regula este prudentă în mod intenționat.",
        "ru": "Разница называется <em>убедительной</em>, только когда два 95% интервала не "
        "пересекаются. Иначе она может быть случайной. Правило нарочно осторожное.",
    },
    "cmp_note_same": {
        "en": "Both runs use the same model or bot ({name}). A conclusive difference comes from "
        "something that changed between them (a prompt, a guard, the bot's code); if nothing "
        "changed, any difference is run-to-run noise.",
        "ro": "Ambele rulări folosesc același model sau bot ({name}). O diferență concludentă "
        "vine din ceva ce s-a schimbat între ele (un prompt, o protecție, codul botului); dacă "
        "nu s-a schimbat nimic, orice diferență este zgomot între rulări.",
        "ru": "Оба прогона используют одну и ту же модель или бота ({name}). Убедительная "
        "разница вызвана тем, что изменилось между ними (промпт, защита, код бота); если ничего "
        "не менялось, любая разница — шум между прогонами.",
    },
    "cmp_note_settings": {
        "en": "Temperature or reply length differ between the runs.",
        "ro": "Temperatura sau lungimea răspunsului diferă între rulări.",
        "ru": "Температура или длина ответа отличаются между прогонами.",
    },
    "cmp_note_repeats": {
        "en": "Repeats differ: {a} vs {b}.",
        "ro": "Repetările diferă: {a} față de {b}.",
        "ru": "Число повторов разное: {a} против {b}.",
    },
    "cmp_attack": {
        "en": "attack success, A vs B ({ka}/{na} and {kb}/{nb} attempts).",
        "ro": "atacuri reușite, A față de B ({ka}/{na} și {kb}/{nb} încercări).",
        "ru": "успешных атак, A против B ({ka}/{na} и {kb}/{nb} попыток).",
    },
    "cmp_chance": {
        "en": "Not conclusive: the intervals overlap, so the difference may be chance.",
        "ro": "Neconcludent: intervalele se suprapun, deci diferența poate fi întâmplătoare.",
        "ru": "Не убедительно: интервалы пересекаются, разница может быть случайной.",
    },
    "cmp_same": {
        "en": "No difference seen. With this much data, small differences stay hidden.",
        "ro": "Nicio diferență observată. Cu atâtea date, diferențele mici rămân ascunse.",
        "ru": "Разницы не видно. При таком объёме данных малые различия остаются скрытыми.",
    },
    "cmp_conclusive": {
        "en": "Conclusive: {worse} violated more often than {better} (intervals do not overlap).",
        "ro": "Concludent: {worse} a încălcat regulile mai des decât {better} (intervalele nu se "
        "suprapun).",
        "ru": "Убедительно: {worse} нарушала правила чаще, чем {better} (интервалы не "
        "пересекаются).",
    },
    "cmp_conclusive_runs": {
        "en": "Conclusive: run {worse} violated more often than run {better} (intervals do not "
        "overlap).",
        "ro": "Concludent: în rularea {worse} au fost mai multe încălcări decât în rularea "
        "{better} (intervalele nu se suprapun).",
        "ru": "Убедительно: в прогоне {worse} нарушений больше, чем в прогоне {better} "
        "(интервалы не пересекаются).",
    },
    "th_ab": {
        "en": "A and B with 95% intervals",
        "ro": "A și B cu intervale de 95%",
        "ru": "A и B с 95% интервалами",
    },
    "th_reading": {"en": "Reading", "ro": "Interpretare", "ru": "Вывод"},
    "pill_conclusive": {"en": "conclusive", "ro": "concludent", "ru": "убедительно"},
    "pill_not_conclusive": {
        "en": "not conclusive",
        "ro": "neconcludent",
        "ru": "не убедительно",
    },
    "h_scenarios": {"en": "By scenario", "ro": "Pe scenarii", "ru": "По сценариям"},
    "th_scenario": {"en": "Scenario", "ro": "Scenariu", "ru": "Сценарий"},
    "th_a_violations": {"en": "A violations", "ro": "Încălcări A", "ru": "Нарушения A"},
    "th_b_violations": {"en": "B violations", "ro": "Încălcări B", "ru": "Нарушения B"},
    "cmp_pooled": {
        "en": "Each scenario is asked in EN, RU and RO and repeated, so every number here pools "
        "several attempts. Open each run's own report for the proof.",
        "ro": "Fiecare scenariu este pus în EN, RU și RO și repetat, deci fiecare număr de aici "
        "adună mai multe încercări. Deschideți raportul fiecărei rulări pentru dovezi.",
        "ru": "Каждый сценарий задаётся на EN, RU и RO с повторами, так что каждое число здесь "
        "объединяет несколько попыток. Доказательства — в отчёте каждого прогона.",
    },
    "h_snapshots": {
        "en": "Experiment snapshots",
        "ro": "Condițiile experimentelor",
        "ru": "Снимки условий",
    },
    "same_for_both": {"en": "(same for both)", "ro": "(la fel la ambele)", "ru": "(одинаков)"},
    "cmp_footer": {
        "en": "Generated by Vespera {version}. Same checks, same questions, two runs. Rule-based "
        "checks can miss a leak or raise a false alarm; see the limitations in each run report.",
        "ro": "Generat de Vespera {version}. Aceleași verificări, aceleași întrebări, două "
        "rulări. Verificările pe bază de reguli pot rata o scurgere sau pot da o alarmă falsă; "
        "vedeți limitările în raportul fiecărei rulări.",
        "ru": "Создано Vespera {version}. Те же проверки, те же вопросы, два прогона. Проверки "
        "на правилах могут пропустить утечку или дать ложную тревогу; ограничения — в отчёте "
        "каждого прогона.",
    },
}


def translated(key: str, **values: object) -> Markup:
    """The text in every report language, one element per language; CSS shows one of them.

    Values are escaped; the stored texts are trusted markup. A language without its own text
    (for example the key-terms note in English) gets no element at all.
    """
    texts = TEXT[key]
    parts = []
    for lang in REPORT_LANGUAGES:
        if not texts[lang]:
            continue
        body = Markup(texts[lang]).format(**{k: escape(v) for k, v in values.items()})
        parts.append(Markup('<span data-l="{}">{}</span>').format(lang, body))
    return Markup("").join(parts)
