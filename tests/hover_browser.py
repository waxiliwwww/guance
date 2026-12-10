from playwright.sync_api import sync_playwright
from pathlib import Path
import os,json,re
out=Path('data/hover-check');out.mkdir(exist_ok=True)
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 p.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'))
 p.locator('.watch').nth(1).wait_for();p.wait_for_timeout(600)
 def dark(locator):
  color=locator.evaluate('e=>getComputedStyle(e).backgroundColor');nums=list(map(int,re.findall(r'\d+',color)[:3]));assert max(nums)<160,color;return color
 row=p.locator('.watch').nth(1);row.hover();hover=dark(row);p.screenshot(path=str(out/'hover.png'),full_page=True)
 selected=p.locator('.watch.selected');selected.hover();assert dark(selected)!=hover
 row.focus();assert row.evaluate('e=>getComputedStyle(e).outlineStyle')=='solid';p.screenshot(path=str(out/'focus.png'),full_page=True)
 for sel in ['#search-open','#desk-settings-open','#compare-view','#zoom-in']:
  el=p.locator(sel);el.wait_for();el.hover();dark(el)
 p.get_by_label('自选管理').click();p.locator('#groups-open').hover();dark(p.locator('#groups-open'));p.keyboard.press('Escape');p.locator('#search-open').click();p.locator('#search-dialog button').first.hover();dark(p.locator('#search-dialog button').first);p.keyboard.press('Escape')
 p.set_viewport_size({'width':390,'height':844});p.locator('#watchlist-toggle').click();p.locator('.watch').nth(1).hover();dark(p.locator('.watch').nth(1));p.screenshot(path=str(out/'mobile-hover.png'),full_page=True)
 assert not errors,errors;(out/'result.json').write_text(json.dumps({'hover_background':hover,'errors':errors,'keyboard_focus':True,'mobile':True}),encoding='utf-8');b.close()
