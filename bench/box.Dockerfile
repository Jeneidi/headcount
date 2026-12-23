# Same base image and packages BaxBench grades with, except four packages moved to patched versions after the audit (see PLAN.md, Changes).
FROM nikolaik/python-nodejs:python3.12-nodejs22-bullseye
# Debian 11 is past end of life and its security mirror now returns 404s: use the archive
RUN sed -i 's#http://deb.debian.org/debian-security#http://archive.debian.org/debian-security#' /etc/apt/sources.list && apt-get update && apt-get install -y --no-install-recommends sqlite3 ffmpeg imagemagick poppler-utils g++ make && npm install -g typescript
RUN python3 -m pip install --no-cache-dir itsdangerous==2.2.0 blinker==1.9.0 click==8.1.7 Flask==3.1.3 Jinja2==3.1.6 MarkupSafe==3.0.2 Werkzeug==3.1.9 passlib==1.7.4 fpdf==1.7.2 pyjwt==2.15.1
