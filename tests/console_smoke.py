"""Optional local smoke check. Start a fresh compact stack first, with demo auth off."""

import os

from playwright.sync_api import expect, sync_playwright


def walkthrough(browser, width):
    tab = browser.new_page(viewport={"width": width, "height": 920})
    errors = []
    tab.on("pageerror", lambda e: errors.append(str(e)))
    tab.set_default_timeout(12000)

    def click(label):
        tab.get_by_role("button", name=label, exact=True).first.click()

    def visible(label):
        expect(tab.get_by_text(label, exact=True).first).to_be_visible(timeout=12000)

    def fits():
        assert tab.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    try:
        tab.goto("http://127.0.0.1:8010/")
        visible("API online")
        click("Add product")
        tab.get_by_label("Product name").fill("Test headphones")
        tab.get_by_label("Product code").fill("QA-" + str(width))
        click("Create product")
        visible("Product created")
        tab.get_by_label("Checkout scenario").select_option("lost_reply")
        click("Place order")
        visible("Existing charge verified without charging twice")
        visible("Demo inbox · complete")
        click("Retry same request")
        visible("Same order returned · no duplicate")
        fits()
        tab.get_by_label("Checkout scenario").select_option("fulfilment_error")
        click("Place order")
        visible("Refund recorded")
        visible("Demo inbox · cancelled")
        tab.get_by_label("Checkout scenario").select_option("outage")
        click("Place order")
        click("Show parked orders")
        visible("Parked")
        click("Restore and replay")
        visible("Demo inbox · complete")
        visible("No parked orders.")
        fits()
        assert not errors, errors
        print(f"Passed at {width}px")
    finally:
        tab.close()


if __name__ == "__main__":
    with sync_playwright() as p:
        chromium = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        for viewport in (1360, 390):
            walkthrough(chromium, viewport)
        chromium.close()
