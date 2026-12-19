# MIREA Debts Analytics v2 (РСБО-01-24)

Полный комплект из 14 SQL-запросов, CTE, оконных функций и `VIEW v_student_debt_summary`.

## Эндпоинты
- `/api/overview` — KPI-карточки
- `/api/ranking` — сводка, `cleared_debts`, `no_debt_cnt`, `% долгов`, `DENSE_RANK()` и `RANK()`
- `/api/view-summary` — чтение напрямую из `v_student_debt_summary`
- `/api/debts` — все открытые долги по семестрам
- `/api/risk-students` — 3+ открытых долга (`STRING_AGG`)
- `/api/problem-courses` — проблемные курсы (`HAVING >= 2`)
- `/api/semesters` — семестры + накопительный итог и доля %
- `/api/top-course-by-semester` — главный курс-должник в каждом семестре (`ROW_NUMBER`)
- `/api/status-matrix` — матрица `access_status × debt_status`
- `/api/students-no-access` — студенты без записей доступа (`LEFT JOIN ... IS NULL`)
- `/api/empty-current-courses` — курсы текущего семестра без записей (`NOT EXISTS`)
- `/api/group-records` — все записи по группе РСБО-01-24

## Запуск на Render
1. Создайте новый репозиторий на GitHub и загрузите распакованные файлы (не архив).
2. На Render создайте новый **Web Service** из этого репозитория.
3. В **Environment Variables** добавьте `DATABASE_URL` из Neon (с `sslmode=require`).
4. В `requirements.txt` уже указано `psycopg[binary]>=3.2.10`.
