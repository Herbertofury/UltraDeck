from __future__ import annotations
import http.server,json,os,pathlib,socketserver,ssl,subprocess,tempfile,threading,sys
from playwright.sync_api import sync_playwright
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from policy_isolated_browser import ensure_isolated_browser, diagnostics as browser_diagnostics
from loaded_extension_identity import observe_loaded_extension
EXT=pathlib.Path(os.environ.get('ULTRADECK_EXTENSION_DIR',str(ROOT/'dist-manual/chromium-mv3'))).resolve();VERSION=os.environ.get('ULTRADECK_EXPECT_VERSION','8.5.0');HEADED=os.environ.get('ULTRADECK_HEADED','').strip().lower() in {'1','true','yes','on'}
CERT=pathlib.Path(tempfile.mkdtemp(prefix='ud-site-options-cert-'))
subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(CERT/'k'),'-out',str(CERT/'c'),'-days','1','-subj','/CN=ultradeck.test'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def page_html():
    posts=''.join(f'<div data-e2e="recommend-list-item-container" data-video-id="{9000000000000000000+i}"><a href="/@tester/video/{9000000000000000000+i}">Video</a><div class="xgplayer-container" id="xgwrapper-0-{9000000000000000000+i}"><video></video></div><section class="x-SectionActionBarContainer"><button data-e2e="like-icon">Like</button></section></div>' for i in range(1,7))
    return f'<!doctype html><html><head><meta charset="utf-8"></head><body><main data-e2e="recommend-list">{posts}</main></body></html>'.encode('utf-8')
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        d=page_html();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(d)));self.end_headers();self.wfile.write(d)
    def log_message(self,*a):pass

def main():
    socketserver.ThreadingTCPServer.daemon_threads=True
    srv=socketserver.ThreadingTCPServer(('127.0.0.1',0),H);tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(CERT/'c',CERT/'k');srv.socket=tls.wrap_socket(srv.socket,server_side=True);threading.Thread(target=srv.serve_forever,daemon=True).start();port=srv.server_address[1]
    browser=ensure_isolated_browser();runtime=browser_diagnostics();profile=pathlib.Path(tempfile.mkdtemp(prefix='ud-site-options-profile-'))
    args=[f'--disable-extensions-except={EXT}',f'--load-extension={EXT}','--no-sandbox',f'--host-resolver-rules=MAP www.tiktok.com 127.0.0.1']
    with sync_playwright() as pw:
        ctx=pw.chromium.launch_persistent_context(str(profile),executable_path=str(browser),headless=not HEADED,ignore_https_errors=True,args=args)
        try:
            seed=ctx.new_page()
            with observe_loaded_extension(ctx,seed,EXT) as loaded_identity:
                seed.goto(f'https://www.tiktok.com:{port}/foryou',wait_until='domcontentloaded',timeout=30000)
                assert seed.evaluate('document.characterSet')=='UTF-8'
                seed.wait_for_function(f"window.__UltraDeck?.version==='{VERSION}'",timeout=15000)
                eid=loaded_identity()
            options=ctx.new_page();options.goto(f'chrome-extension://{eid}/options.html',wait_until='domcontentloaded',timeout=20000)
            identity=options.evaluate("() => ({ id: chrome.runtime.id, name: chrome.runtime.getManifest().name, version: chrome.runtime.getManifest().version })")
            assert identity=={'id':eid,'name':'UltraDeck','version':VERSION}, identity
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            ids=['tumblr','patreon','x','tiktok'];assert all(options.locator(f'#site-{x}').is_checked() for x in ids)
            # Exercise the actual packaged options and popup in the same fresh
            # extension profile, with the receiving options document left open.
            options.evaluate("window.__udOptionsFixture = 'original'")
            with ctx.expect_page(timeout=15000) as new_window:
                peer_window=options.evaluate("async () => (await chrome.windows.create({url:location.href,type:'normal'})).id")
            peer=new_window.value
            peer.wait_for_url(f'chrome-extension://{eid}/options.html',timeout=15000)
            peer.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            assert peer.evaluate("async () => (await chrome.windows.getCurrent()).id")==peer_window
            assert options.evaluate("async () => (await chrome.windows.getCurrent()).id")!=peer_window
            assert peer.evaluate("() => chrome.runtime.id")==eid
            peer.evaluate("window.__udOptionsFixture = 'peer'")
            assert all(not page.locator('#surround-tumblr').is_checked() for page in (options,peer))
            peer.locator('#surround-tumblr').check()
            peer.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            options.wait_for_function("document.getElementById('surround-tumblr').checked",timeout=5000)
            assert options.evaluate("async () => (await chrome.storage.local.get('ultradeckSurroundSites')).ultradeckSurroundSites.tumblr") is True
            options.locator('#surround-tumblr').uncheck()
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            peer.wait_for_function("!document.getElementById('surround-tumblr').checked",timeout=5000)
            assert peer.evaluate("async () => (await chrome.storage.local.get('ultradeckSurroundSites')).ultradeckSurroundSites.tumblr") is False
            assert all(page.locator(f'#site-{sid}').is_checked() for page in (options,peer) for sid in ids)
            popup=ctx.new_page()
            popup.goto(f'chrome-extension://{eid}/popup.html',wait_until='domcontentloaded',timeout=20000)
            assert popup.evaluate("() => chrome.runtime.id")==eid
            popup.wait_for_function("document.getElementById('status').textContent!=='Connecting' && [...document.querySelectorAll('[data-site]')].every(e=>e.checked)",timeout=5000)
            popup.locator('#site-x').uncheck()
            for page in (options,peer):
                page.wait_for_function("!document.getElementById('site-x').checked",timeout=5000)
            assert options.evaluate("async () => (await chrome.storage.local.get('ultradeckSites')).ultradeckSites.x") is False
            popup.locator('#site-x').check()
            for page in (options,peer):
                page.wait_for_function("document.getElementById('site-x').checked",timeout=5000)
            assert peer.evaluate("async () => (await chrome.storage.local.get('ultradeckSites')).ultradeckSites.x") is True
            assert all(page.locator(f'#site-{sid}').is_checked() for page in (options,peer) for sid in ids)
            assert all(not page.locator(f'#surround-{sid}').is_checked() for page in (options,peer) for sid in ids)
            assert options.evaluate("window.__udOptionsFixture")=='original'
            assert peer.evaluate("window.__udOptionsFixture")=='peer'
            # Reverse direction: an already-open popup must observe an options
            # edit, and its next different-site save cannot overwrite that edit.
            options.locator('#site-patreon').uncheck()
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            popup.wait_for_function("!document.getElementById('site-patreon').checked",timeout=5000)
            popup.locator('#site-x').uncheck()
            for page in (options,peer):
                page.wait_for_function("!document.getElementById('site-patreon').checked && !document.getElementById('site-x').checked",timeout=5000)
            expected={'tumblr':True,'patreon':False,'x':False,'tiktok':True}
            assert options.evaluate("async () => (await chrome.storage.local.get('ultradeckSites')).ultradeckSites")==expected
            # The same ID follows later committed edits after earlier writes
            # have settled; no reload or simultaneous-write atomic claim.
            peer.locator('#site-x').check()
            peer.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            popup.wait_for_function("document.getElementById('site-x').checked",timeout=5000)
            popup.locator('#site-x').uncheck()
            options.wait_for_function("!document.getElementById('site-x').checked",timeout=5000)
            popup.locator('#site-x').check()
            options.wait_for_function("document.getElementById('site-x').checked",timeout=5000)
            options.locator('#site-patreon').check()
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            popup.wait_for_function("document.getElementById('site-patreon').checked",timeout=5000)
            for page in (options,peer,popup):
                page.wait_for_function("[...document.querySelectorAll('[data-site]')].every(el=>el.checked)",timeout=5000)
            assert all(page.locator(f'#site-{sid}').is_checked() for page in (options,peer,popup) for sid in ids)
            assert options.evaluate("window.__udOptionsFixture")=='original'
            assert peer.evaluate("window.__udOptionsFixture")=='peer'
            print('PASS actual packaged cross-window options and popup storage synchronization without reload')
            print('PASS actual packaged popup receives options edits and preserves unrelated committed site settings')
            popup.close()
            # Mount the actual packaged popup as an inactive extension tab in
            # the *same window* as the isolated supported seed. The normal
            # browser tabs query must still target the real synthetic seed,
            # without replacing or faking the extension messaging API.
            seed_info=options.evaluate("async url => (await chrome.tabs.query({})).find(t=>t.url===url)",seed.url)
            assert seed_info and seed_info["id"] and seed_info["windowId"]
            seed.bring_to_front()
            with ctx.expect_page(timeout=15000) as new_popup:
                created=options.evaluate("""async ({windowId,url}) =>
                  await chrome.tabs.create({windowId,url,active:false})""",
                  {"windowId":seed_info["windowId"],"url":f'chrome-extension://{eid}/popup.html'})
            surround_popup=new_popup.value
            surround_popup.wait_for_url(f'chrome-extension://{eid}/popup.html',timeout=15000)
            assert created["windowId"]==seed_info["windowId"]
            assert surround_popup.evaluate("() => chrome.runtime.id")==eid
            surround_popup.wait_for_function("document.getElementById('status').textContent.startsWith('Live')",timeout=10000)
            assert surround_popup.evaluate("async () => (await chrome.tabs.query({active:true,currentWindow:true}))[0].id")==seed_info["id"]
            assert surround_popup.locator('#surround').is_enabled()
            assert not surround_popup.locator('#surround').is_checked()
            # A DOM click in a background document uses the real packaged
            # checkbox event and storage/bridge, without focusing it as a tab.
            surround_popup.evaluate("document.getElementById('surround').click()")
            options.wait_for_function("document.getElementById('surround-tiktok').checked",timeout=5000)
            seed.wait_for_function("window.__UltraDeck.diagnostics().surroundMode===true",timeout=10000)
            assert surround_popup.locator('#surround').is_checked()
            assert surround_popup.evaluate("async () => (await chrome.tabs.query({active:true,currentWindow:true}))[0].id")==seed_info["id"]
            assert options.evaluate("async () => (await chrome.storage.local.get('ultradeckSurroundSites')).ultradeckSurroundSites.tiktok") is True
            # An unrelated options edit cannot be overwritten by the popup.
            options.evaluate("document.getElementById('surround-tumblr').click()")
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            surround_popup.evaluate("document.getElementById('surround').click()")
            options.wait_for_function("!document.getElementById('surround-tiktok').checked && document.getElementById('surround-tumblr').checked",timeout=5000)
            seed.wait_for_function("window.__UltraDeck.diagnostics().surroundMode===false",timeout=10000)
            assert not surround_popup.locator('#surround').is_checked()
            assert options.evaluate("async () => (await chrome.storage.local.get('ultradeckSurroundSites')).ultradeckSurroundSites") == {'tumblr':True,'patreon':False,'x':False,'tiktok':False}
            # Options-to-popup preference hydration, still same active seed.
            options.evaluate("document.getElementById('surround-tiktok').click()")
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            surround_popup.wait_for_function("document.getElementById('surround').checked",timeout=5000)
            seed.wait_for_function("window.__UltraDeck.diagnostics().surroundMode===true",timeout=10000)
            surround_popup.reload(wait_until='domcontentloaded')
            surround_popup.wait_for_function("document.getElementById('status').textContent.startsWith('Live') && document.getElementById('surround').checked",timeout=10000)
            assert surround_popup.evaluate("async () => (await chrome.tabs.query({active:true,currentWindow:true}))[0].id")==seed_info["id"]
            surround_popup.evaluate("document.getElementById('surround').click()")
            options.wait_for_function("!document.getElementById('surround-tiktok').checked",timeout=5000)
            seed.wait_for_function("window.__UltraDeck.diagnostics().surroundMode===false",timeout=10000)
            options.evaluate("document.getElementById('surround-tumblr').click()")
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            assert all(options.locator(f'#site-{sid}').is_checked() for sid in ids)
            assert all(not options.locator(f'#surround-{sid}').is_checked() for sid in ids)
            print('PASS actual packaged portable popup surround checkbox toggles live synthetic seed and preserves unrelated options')
            surround_popup.close()
            peer.close()
            for sid in ids: options.locator(f'#site-{sid}').uncheck()
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            options.reload(wait_until='domcontentloaded');options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            assert all(not options.locator(f'#site-{x}').is_checked() for x in ids)
            seed.wait_for_load_state('domcontentloaded');seed.wait_for_timeout(250)
            assert seed.evaluate("!window.__UltraDeck && !document.querySelector('#tu-ultrawide-deck-shell')")
            options.locator('#site-tiktok').check();options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            seed.wait_for_load_state('domcontentloaded');seed.wait_for_function(f"window.__UltraDeck?.version==='{VERSION}'",timeout=15000)
            assert seed.evaluate("document.documentElement.dataset.tuSiteEnabled==='1' && !!document.querySelector('#tu-ultrawide-deck-shell')")
            for sid in ['tumblr','patreon','x']: options.locator(f'#site-{sid}').check()
            options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000);options.reload(wait_until='domcontentloaded');options.wait_for_function("document.getElementById('save-state').textContent==='Saved'",timeout=5000)
            final={sid:options.locator(f'#site-{sid}').is_checked() for sid in ids}
            out={'browser':runtime,'headed':HEADED,'extensionId':eid,'finalSites':final,'tiktokEnabled':seed.evaluate("document.documentElement.dataset.tuSiteEnabled"),'version':seed.evaluate('window.__UltraDeck?.version||null')};print(json.dumps(out,indent=2))
            assert all(final.values()) and out['tiktokEnabled']=='1' and out['version']==VERSION
            assert (runtime['policyIsolated'] or runtime['explicitCleanBrowser']) and not runtime['hostPoliciesModified']
        finally:
            ctx.close();srv.shutdown();srv.server_close()
if __name__=='__main__':main()
