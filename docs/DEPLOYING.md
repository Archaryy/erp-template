# Running it on a server

On your own computer nothing changes: `python manage.py runserver` with SQLite, as in the README. This page is for a server, or for trying the server setup at home.

You need [Docker](https://www.docker.com/products/docker-desktop/). It runs three parts: the database (PostgreSQL), the app, and with a domain also Caddy, which takes care of HTTPS.

## Try it on your own computer

```powershell
python make_env.py
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Open http://localhost:8000. If that port is taken, add `PORT=8010` to `.env`, run `docker compose up -d` and use 8010.

This is a new, empty system. It does not see your `db.sqlite3`. For sample data: `docker compose exec web python manage.py seed_demo`.

Stop it with `docker compose down`; the data stays. `docker compose down -v` also **deletes all data**.

## On a server with a domain

1. Point the domain (for example `erp.example.com`) to the server's address, and open ports 80 and 443.
2. On the server, get the code and run:

```bash
python3 make_env.py erp.example.com
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Caddy gets the HTTPS certificate by itself and renews it. Make the superuser right away and choose a strong password: the site is public from the moment it runs.

When HTTPS has worked well for some days, add `DJANGO_HSTS_SECONDS=31536000` to `.env`: browsers then refuse plain HTTP for a year.

## A public demo

For a portfolio: visitors pick a role on the login page, without a password. **Everything is deleted every night at 3 o'clock** (company time) and starts again with the sample company.

```bash
python3 make_env.py demo.example.com --demo
docker compose up -d --build
```

### From nothing to online

You need a small server with a recent Ubuntu LTS and 2 GB of memory, and a domain name. Both cost money and are ordered in your own name.

1. **Make a key**, on your own computer in PowerShell. It replaces a password for the server. Press Enter at the file question.

```powershell
ssh-keygen -t ed25519
Get-Content $HOME\.ssh\id_ed25519.pub
```

2. **Order the server** and paste that one line (it starts with `ssh-ed25519`) where it asks for an SSH key. Never share the other file, without `.pub`. Write down the server's IP address.
3. **Point the domain**: at the domain shop, add a DNS record of type `A`, name `demo`, value the IP address. At Cloudflare, set it to "DNS only" (grey cloud), or getting the certificate can fail.
4. **Log in** with `ssh root@THE-IP-ADDRESS`, then install what is needed and close every door except these three:

```bash
apt update && apt upgrade -y
apt install -y git docker.io docker-compose-v2 docker-buildx
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443 && ufw --force enable
```

5. **Start the demo**, with your own repository and domain:

```bash
git clone https://github.com/YOUR-NAME/erp-template.git
cd erp-template
python3 make_env.py demo.example.com --demo
docker compose up -d --build
```

6. Open `https://demo.example.com`. The first time can take some minutes. If it doesn't work, `docker compose ps` shows which part is down and `docker compose logs --tail 50` says why.

To stop paying, delete the server at the provider: a server that is only switched off usually still costs money.

### Good to know

Use a separate server or folder for it, never the one of a real company. As a safety net, the reset refuses to run on a database that already had data when the demo was switched on.

In a demo nobody can manage users or roles, upload files, or open the admin site. Visitors can see what other visitors typed until the next night. To start fresh right now: `docker compose exec web python manage.py reset_demo`.

Without Docker, on your own computer (it uses its own file, `demo.sqlite3`):

```powershell
$env:DJANGO_DEMO = "1"
python manage.py migrate
python manage.py reset_demo
python manage.py runserver
```

Close that PowerShell window afterwards, or run `Remove-Item Env:DJANGO_DEMO`, to go back to your normal data.

## Update

Make a backup first (below), then:

```bash
git pull
docker compose up -d --build
```

Every start runs `migrate` and `seed_roles` by itself. Changes made on the Roles page are kept.

## Backup

Three things belong together: the database, the uploads and `.env`.

```bash
docker compose exec db pg_dump -U erp -Fc -f /tmp/erp.dump erp
docker compose cp db:/tmp/erp.dump erp.dump
docker compose cp web:/data/media media-backup
```

Keep them, and a copy of `.env`, on another computer. To put a database back (this **replaces** what is there now):

```bash
docker compose stop web
docker compose cp erp.dump db:/tmp/erp.dump
docker compose exec db pg_restore -U erp -d erp --clean --if-exists /tmp/erp.dump
docker compose start web
```

Try a restore once before you need it.

## Settings

`make_env.py` writes `.env` once and never overwrites it. **Keep the passwords in it:** the database keeps its first password, so a new one locks the app out. After a change in `.env`, run `docker compose up -d`.

The app refuses to start on a server with a missing, short or default secret key, or without its address. All settings are in `.env.example`.

## When something is wrong

- `docker compose ps` shows what runs, `docker compose logs web` shows errors.
- "Bad Request (400)": the address in the browser is not in `DJANGO_ALLOWED_HOSTS`.
- You keep landing on `https://` and it doesn't open: `DJANGO_HTTPS=1` without a domain. Set it to `0` at home.

## Without Docker

Install `requirements-server.txt`, set the variables from `.env.example`, run `collectstatic`, `migrate` and `seed_roles`, and start `gunicorn config.wsgi` behind a proxy with HTTPS. Set `DJANGO_BEHIND_PROXY=1` only when that proxy sets `X-Forwarded-Proto` and `X-Forwarded-For` itself. Never let the web server publish the media folder: the app checks who may see a file.
