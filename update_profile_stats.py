#!/usr/bin/env python3
"""Refresh the animated profile statistics without changing its visual design.

Requires Python 3.10+ and the repository-scoped GITHUB_TOKEN in Actions.
No third-party Python dependencies, personal access tokens, or private-repo reads.
"""
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

W=880
BG='#0d1117'; RED='#f34b4f'; WHITE='#e6edf3'; MUTED='#8b949e'; DIM='#454b54'
css="""
svg {font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', monospace;}
.tile {transform-box:fill-box;transform-origin:center;animation:assemble 14s cubic-bezier(.2,.65,.25,1) var(--d,0s) infinite;}
.reveal {transform-box:fill-box;transform-origin:center;animation:reveal 14s ease var(--d,0s) infinite;}
.scan {animation:scan 6s ease-in-out infinite;}
.cursor {animation:cursor 1.1s step-end infinite;}
.line {stroke-dasharray:1000;stroke-dashoffset:0;animation:draw 14s ease var(--d,0s) infinite;}
@keyframes assemble {0%,2% {opacity:0;transform:translate(var(--dx,0px),var(--dy,0px)) scale(.22)} 12%,87% {opacity:1;transform:translate(0,0) scale(1)} 97%,100% {opacity:0;transform:translate(0,0) scale(.36)}}
@keyframes reveal {0%,3% {opacity:0;transform:translateY(8px)} 13%,88% {opacity:1;transform:translateY(0)} 97%,100% {opacity:0;transform:translateY(0)}}
@keyframes draw {0%,3% {stroke-dashoffset:1000;opacity:0} 17%,87% {stroke-dashoffset:0;opacity:1} 98%,100% {stroke-dashoffset:0;opacity:0}}
@keyframes scan {0%,100% {opacity:.0} 40%,55% {opacity:.6}}
@keyframes cursor {50% {opacity:0}}
@media(prefers-reduced-motion:reduce) {.tile,.reveal,.scan,.cursor,.line{animation:none!important;opacity:1;transform:none;stroke-dashoffset:0}}
"""
def esc(x): return escape(str(x),quote=True)
def svg(name,h,body,w=W,desc=''):
    source=f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img"><title>{esc(name)}</title><desc>{esc(desc or name)}</desc><style>{css}</style><rect width="{w}" height="{h}" fill="{BG}"/>{body}</svg>'
    ET.fromstring(source)
    return source
def text(x,y,s,size=14,color=WHITE,weight=400,anchor='start',more=''):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" text-anchor="{anchor}" {more}>{esc(s)}</text>'
def rect(x,y,w,h,color,rx=1.5,extra=''):
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{rx}" fill="{color}" {extra}/>'
def tile(x,y,s,c,d=None,dx=0,dy=0,rx=1.2):
    d = .1 if d is None else d
    return rect(x,y,s,s,c,rx,f'class="tile" style="--d:{d:.3f}s;--dx:{dx:.2f}px;--dy:{dy:.2f}px"')
def group(content,d=.1):
    return f'<g class="reveal" style="--d:{d:.2f}s">{content}</g>'
def head(label,cmd,y=30,x=24):
    return group(rect(x,y-11,10,10,RED,2)+text(x+20,y,label,16,WHITE,700)+text(x+20+len(label)*9.8+16,y,cmd,12,MUTED))
def rule(x1,y,x2):
    return f'<path d="M{x1} {y}H{x2}" stroke="#252a31" stroke-width="1" />'

API = 'https://api.github.com'
QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

def request_json(path, token, payload=None):
    headers = {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'HopeZaa-profile-stats',
    }
    data = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode()
    with urlopen(Request(API + path, data=data, headers=headers), timeout=30) as response:
        return json.load(response)

def nonnegative(value):
    if type(value) is not int or value < 0:
        raise ValueError('Expected a nonnegative integer from GitHub')
    return value

def fetch_stats(login, token, now):
    # Use UTC calendar days for consistency with the date labels in the API.
    today = now.date()
    since = today - timedelta(days=364)
    answer = request_json('/graphql', token, {
        'query': QUERY,
        'variables': {
            'login': login,
            'from': since.isoformat() + 'T00:00:00Z',
            'to': now.isoformat().replace('+00:00','Z'),
        },
    })
    if answer.get('errors'):
        raise RuntimeError('GitHub GraphQL contribution query failed: ' +
                           '; '.join(str(e.get('message','Unknown error')) for e in answer['errors']))
    collection = answer['data']['user']['contributionsCollection']
    calendar = collection['contributionCalendar']
    days = {}
    for week in calendar['weeks']:
        for day in week['contributionDays']:
            d = date.fromisoformat(day['date'])
            if since <= d <= today:
                days[d] = nonnegative(day['contributionCount'])
    if not days or len(days) < 360 or sum(days.values()) != nonnegative(calendar['totalContributions']):
        raise RuntimeError('Incomplete contribution calendar; keeping previous SVGs')
    repos = []
    page = 1
    while True:
        batch = request_json('/users/' + quote(login, safe='') + '/repos?type=owner&sort=full_name&per_page=100&page=' + str(page), token)
        if not isinstance(batch, list):
            raise RuntimeError('Unexpected repository API response')
        repos.extend(r for r in batch if not r.get('private', True) and r['owner']['login'].lower() == login.lower())
        if len(batch) < 100:
            break
        page += 1
    return today, since, days, nonnegative(collection['totalCommitContributions']), repos

def days_label(n):
    return f'{n} day' + ('s' if n != 1 else '')

def render(today, since, days, commits, repos):
    active = sum(v > 0 for v in days.values())
    total_contributions = sum(days.values())
    stars = sum(nonnegative(r['stargazers_count']) for r in repos)
    forks = sum(nonnegative(r['forks_count']) for r in repos)
    metrics = [('Commits', commits), ('Repos', len(repos)), ('Days active', active),
               ('Stars', stars), ('Forks', forks)]
    # Same metric as the original: share of public repos by primary language.
    all_languages = Counter(r['language'] for r in repos if r.get('language'))
    langs = sorted(all_languages.items(), key=lambda p: (-p[1], p[0]))
    total = sum(all_languages.values())
    if len(langs) > 7:
        langs = langs[:6] + [('Other', sum(n for _,n in langs[6:]))]
    colors = ['#f34b4f','#c8323b','#952b38','#ef776b','#ffafa0','#6d3947','#794d58','#b9a1a2']
    body = head('stats','$ gh repo list',30,24) + head('languages','primary language / repo',30,485)
    maxv = max(1, *(v for _,v in metrics))
    for i,(label,value) in enumerate(metrics):
        x=39+i*88; baseline=178
        count=max(1,round(value/maxv*17)) if value else 0
        for k in range(count):
            y=baseline-(k+1)*7.05
            body+=group(rect(x,y,61,5.8,('#f34b4f' if k>=count-2 else '#a72d37'),1.0),.2+k*.075+i*.10)
        number = f'{value:,}'
        size = min(16, 75 / max(len(number),1) / .62)
        body+=group(text(x+30,baseline-count*7.05-10,number,size,WHITE,700,'middle')+text(x+30,198,label,11,MUTED,500,'middle'),.45+i*.14)
    body+=rule(28,180,467)
    quotas=[n/total*100 for _,n in langs] if total else []
    nn=[int(a) for a in quotas]
    for i in sorted(range(len(nn)),key=lambda i:quotas[i]-nn[i],reverse=True)[:100-sum(nn)]:
        nn[i]+=1
    waffle=[]
    for i,count in enumerate(nn):
        waffle += [colors[i]]*count
    if not total:
        waffle=['#24272e']*100
        body+=text(662,65,'No language data',12,MUTED)
    for i,col in enumerate(waffle):
        row=i//10; column=i%10
        body+=tile(492+column*13,53+row*13,11.4,col,.28+row*.08+column*.045,rx=1.1)
    for i,(label,value) in enumerate(langs):
        y=65+i*19
        label=label if len(label)<=21 else label[:20]+'…'
        body+=group(rect(645,y-10,9,9,colors[i],2)+text(662,y,label,12,WHITE)+text(850,y,f'{value/total*100:.1f}%',12,MUTED,anchor='end'),.35+i*.12)
    body+=text(492,198,f'{total} repositories with a primary language',10.5,MUTED)
    body+=text(24,221,f'Auto-updated · {today:%d %b %Y} · public repos / GitHub commits (365 days)',10.6,MUTED)
    body+=rule(24,238,856)
    stats=svg('stats',250,body,desc='GitHub commits in the last 365 days, active contribution days, public owned repositories, stars and forks. Languages are primary-language repository shares.')
    # Keep the original red grid, animations, positions and streak display.
    start=since-timedelta(days=(since.weekday()+1)%7)
    weeks=((today-start).days//7)+1
    longest=run=0
    for i in range((today-since).days+1):
        run=run+1 if days.get(since+timedelta(days=i),0) else 0
        longest=max(longest,run)
    curr=0; d=today
    if not days.get(d,0):
        d-=timedelta(days=1)
    while d>=since and days.get(d,0):
        curr+=1; d-=timedelta(days=1)
    body=head('activity','$ gh api graphql')
    heat=['#24272e','#622329','#a82e38','#d74447','#fe6b62']
    seen=set()
    x0=37;dx=11.2;y0=69;dy=12.7
    last_label=-10
    for c in range(weeks):
        for r in range(7):
            d=start+timedelta(days=c*7+r)
            if d<since or d>today:
                continue
            if (d.year,d.month) not in seen:
                seen.add((d.year,d.month))
                # Skip a very short starting month instead of overlapping January.
                if (d.day<=7 or c>=2) and c-last_label>=3:
                    body+=text(x0+c*dx,55,d.strftime('%b'),10,MUTED)
                    last_label=c
            v=days.get(d,0)
            level=0 if not v else min(4,1+int(math.log2(v)))
            body+=tile(x0+c*dx,y0+r*dy,9.7,heat[level],.25+c*.018+r*.026,rx=1.35)
    for r,label in [(1,'M'),(3,'W'),(5,'F')]:
        body+=text(21,y0+r*dy+8,label,10,MUTED)
    body+=group(text(37,182,f'{total_contributions:,} GitHub contributions · {since:%d %b %Y} – {today:%d %b %Y}',11.3,MUTED),.9)
    body+=text(541,182,'Less',10,MUTED)
    for i,color in enumerate(heat):
        body+=rect(574+i*12,173,10,10,color,1.5)
    body+=text(638,182,'More',10,MUTED)
    body+=group(text(700,62,'Active days',11.5,MUTED)+text(700,87,days_label(active),24,WHITE,700)+text(700,110,'Longest run',11.5,MUTED)+text(700,133,days_label(longest),20,RED,700)+text(700,154,'Recent run',11.5,MUTED)+text(700,176,days_label(curr),20,WHITE,700),.85)
    body+=rule(24,202,856)
    activity=svg('activity',213,body,desc=f'GitHub contributions in the past 365 days: {total_contributions}; active days: {active}; longest run: {longest}; current run: {curr}.')
    return stats,activity,metrics,total_contributions

def main():
    login=os.environ.get('PROFILE_LOGIN','HopeZaa')
    token=os.environ.get('GITHUB_TOKEN')
    if not token:
        raise RuntimeError('GITHUB_TOKEN is required')
    root=Path(__file__).resolve().parent
    # Retrieve and validate everything before touching the published files.
    stats,activity,metrics,total_contributions=render(*fetch_stats(login,token,datetime.now(timezone.utc).replace(microsecond=0)))
    (root/'assets/stats.svg').write_text(stats,encoding='utf-8')
    (root/'assets/activity.svg').write_text(activity,encoding='utf-8')
    # Only the accessibility labels and obsolete source note in README are updated.
    readme=root/'README.md'
    md=readme.read_text(encoding='utf-8')
    metric_alt='GitHub statistics: '+', '.join(f'{k}: {v:,}' for k,v in metrics)+'. Language share by public repository.'
    activity_alt=f'GitHub contribution activity: {total_contributions:,} contributions in the past 365 days.'
    for name,label in [('stats',metric_alt),('activity',activity_alt)]:
        md=re.sub(r'(<img\s+src="assets/'+name+r'\.svg"[^>]*?\balt=")[^"]*(")',lambda m:m[1]+esc(label)+m[2],md,count=1)
    md=re.sub(r'<!-- Source: public GitHub repositories, commits and current profile; snapshot [^\n]*? -->',
              '<!-- Stats and activity are refreshed hourly by GitHub Actions from the GitHub API. Languages: public repositories by primary language. Devicon icons: https://github.com/devicons/devicon (MIT). SVG animations support reduced motion. -->',md)
    readme.write_text(md,encoding='utf-8')
    doc=root/'assets/README.md'
    if doc.exists():
        old=doc.read_text(encoding='utf-8')
        new=old.replace('The activity and repository statistics are a public-data snapshot dated 23 December 2026.', 'The activity and repository statistics refresh hourly via GitHub Actions.')
        if old!=new:
            doc.write_text(new,encoding='utf-8')
    print('Refreshed animated statistics:', ', '.join(f'{k}={v}' for k,v in metrics),
          f'; contribution calendar={total_contributions}')

if __name__=='__main__':
    main()
