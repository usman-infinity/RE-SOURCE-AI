"""NiceGUI entry point for the RE:SOURCE AI SaveFood demo."""

from copy import deepcopy
import json
from threading import RLock
from typing import Any

from dotenv import load_dotenv
from nicegui import run, ui

from ai_engine import AIServiceError, get_ai_match
from database import add_surplus_entry, get_mock_surplus

load_dotenv()

INVENTORY: list[dict[str, Any]] = get_mock_surplus()
INVENTORY_LOCK = RLock()


def _inventory_snapshot() -> list[dict[str, Any]]:
    with INVENTORY_LOCK:
        return deepcopy(INVENTORY)


@ui.refreshable
def inventory_panel() -> None:
    available = [
        item
        for item in _inventory_snapshot()
        if item.get("allocation_status") == "AVAILABLE"
    ]
    meals = sum(int(item.get("estimated_meals", 0)) for item in available)

    with ui.row().classes("w-full grid grid-cols-1 md:grid-cols-2 gap-4"):
        with ui.card().classes("app-card w-full"):
            ui.label("Available surplus items").classes("text-sm text-grey-7")
            ui.label(str(len(available))).classes("text-3xl font-bold")
        with ui.card().classes("app-card w-full"):
            ui.label("Estimated meals / servings").classes("text-sm text-grey-7")
            ui.label(f"{meals:,}").classes("text-3xl font-bold")

    with ui.card().classes("app-card w-full"):
        ui.label("Available inventory").classes("text-lg font-semibold")
        if not available:
            ui.label("No available items right now.").classes("text-grey-7")
        for item in available:
            quantity_text = item.get("quantity")
            if not isinstance(quantity_text, str) or not quantity_text.strip():
                quantity_text = f"{item['quantity_kg']:g} kg"
            with ui.row().classes("w-full items-center justify-between border-b py-3"):
                with ui.column().classes("gap-0"):
                    ui.label(item["food_item"]).classes("font-semibold")
                    ui.label(item["hotel"]).classes("text-sm text-grey-7")
                with ui.column().classes("items-end gap-0"):
                    ui.label(quantity_text)
                    ui.label(f"Pickup: {item['pickup_deadline']}").classes(
                        "text-sm text-grey-7"
                    )


@ui.page("/")
def home() -> None:
    dark_mode = ui.dark_mode()
    dark_mode.disable()

    ui.add_css(
        """
        body { background: #f3f7f5; }
        body.body--dark { background: #101923; }
        body.body--dark .app-drawer { background: #17212d; color: #f8fafc; }
        .main-shell { max-width: 1180px; margin: 0 auto; gap: 1.25rem; }
        .app-card { border-radius: 14px; }
        .density-compact .app-card { padding: .75rem; }
        .density-comfortable .app-card { padding: 1.25rem; }
        .drawer-content.density-compact { gap: .45rem; }
        .drawer-content.density-comfortable { gap: 1rem; }
        @media (max-width: 640px) {
            .main-shell { padding: 1rem; gap: .75rem; }
        }
        """
    )

    with ui.header().classes("items-center justify-between bg-emerald-800 text-white"):
        with ui.row().classes("items-center gap-3"):
            drawer_toggle = ui.button(
                "Menu",
                icon="menu",
            ).props("flat color=white")
            ui.label("RE:SOURCE AI").classes("text-h5 font-bold")
        ui.label("SaveFood surplus coordination").classes("text-sm")

    with ui.left_drawer(value=True).classes("app-drawer") as drawer:
        with ui.column().classes(
            "drawer-content density-comfortable w-full gap-3 p-4"
        ) as drawer_content:
            ui.label("Customize your workspace").classes("text-lg font-semibold")
            ui.label("Interface spacing")
            density_picker = ui.radio(
                ["Comfortable", "Compact"],
                value="Comfortable",
            ).props("inline")
            ui.label("Theme")
            theme_picker = ui.radio(
                ["Light", "Dark"],
                value="Light",
            ).props("inline")
            ui.separator()
            reset_button = ui.button(
                "Reset layout",
                icon="restart_alt",
            ).props("outline")
            ui.button(
                "Donor / Hotel",
                on_click=lambda: setattr(tabs, "value", donor_tab),
            ).props("flat")
            ui.button(
                "Receiver / Shelter",
                on_click=lambda: setattr(tabs, "value", receiver_tab),
            ).props("flat")

    with ui.column().classes("main-shell density-comfortable w-full p-6") as main_shell:
        ui.label("Surplus food, matched with care").classes("text-3xl font-bold")
        ui.label(
            "Share available food with shelters using inventory-grounded AI support."
        ).classes("text-grey-7")
        inventory_panel()

        with ui.tabs().classes("w-full") as tabs:
            donor_tab = ui.tab("Donor / Hotel")
            receiver_tab = ui.tab("Receiver / Shelter")

        with ui.tab_panels(tabs, value=donor_tab).classes("w-full"):
            with ui.tab_panel(donor_tab):
                with ui.card().classes("app-card w-full"):
                    ui.label("Add surplus food").classes("text-xl font-semibold")
                    hotel_name = ui.input("Hotel name").classes("w-full")
                    food_item = ui.input("Food item").classes("w-full")
                    quantity = ui.input(
                        "Quantity",
                        placeholder="For example: 20 kg or 80 meals",
                    ).classes("w-full")
                    pickup_time = ui.input(
                        "Pickup time",
                        placeholder="For example: Today, 8:00 PM",
                    ).classes("w-full")

                    def submit_surplus() -> None:
                        try:
                            with INVENTORY_LOCK:
                                entry = add_surplus_entry(
                                    INVENTORY,
                                    hotel=str(hotel_name.value or ""),
                                    item=str(food_item.value or ""),
                                    quantity=str(quantity.value or ""),
                                    pickup_window=str(pickup_time.value or ""),
                                    location="Location not provided",
                                    category="Hot Meal",
                                    storage_type="Room Temp",
                                )
                        except (TypeError, ValueError) as exc:
                            ui.notify(str(exc), type="negative")
                            return

                        ui.notify(
                            f"Added {entry['food_item']} from {entry['hotel']}.",
                            type="positive",
                        )
                        hotel_name.value = ""
                        food_item.value = ""
                        quantity.value = ""
                        pickup_time.value = ""
                        inventory_panel.refresh()

                    ui.button(
                        "Add surplus",
                        icon="add",
                        on_click=submit_surplus,
                    ).props("color=positive")

            with ui.tab_panel(receiver_tab):
                with ui.card().classes("app-card w-full"):
                    ui.label("Find a food match").classes("text-xl font-semibold")
                    shelter_request = ui.textarea(
                        "What does the shelter need?",
                        placeholder="For example: We need food for 50 people tonight.",
                    ).classes("w-full")
                    match_status = ui.label().classes("text-negative")
                    with ui.column().classes("w-full") as result_panel:
                        pass

                    async def find_match() -> None:
                        request = str(shelter_request.value or "").strip()
                        if not request:
                            match_status.set_text("Enter a shelter request first.")
                            return

                        match_status.set_text("")
                        result_panel.clear()
                        with result_panel:
                            with ui.row().classes("items-center gap-3"):
                                ui.spinner(size="lg")
                                ui.label("Checking available surplus...")
                        try:
                            inventory = _inventory_snapshot()
                            result = await run.io_bound(
                                get_ai_match,
                                inventory,
                                request,
                            )
                        except (AIServiceError, ValueError) as exc:
                            result_panel.clear()
                            match_status.set_text(str(exc))
                            ui.notify(str(exc), type="negative")
                            return

                        result_panel.clear()
                        with result_panel:
                            with ui.card().classes("app-card w-full"):
                                if result["match_found"]:
                                    ui.label("Match found").classes(
                                        "text-lg font-semibold text-positive"
                                    )
                                    ui.label(
                                        f"{result['item']} · {result['quantity']}"
                                    )
                                    ui.label(f"Hotel: {result['hotel']}")
                                else:
                                    ui.label("No verified match found").classes(
                                        "text-lg font-semibold"
                                    )
                                ui.label(result["reasoning"]).classes("text-grey-7")
                                ui.label("Raw JSON result").classes(
                                    "mt-3 font-semibold"
                                )
                                ui.code(
                                    json.dumps(result, ensure_ascii=False, indent=2),
                                    language="json",
                                ).classes("w-full")

                    ui.button(
                        "Find match",
                        icon="search",
                        on_click=find_match,
                    ).props("color=primary")

        with ui.card().classes("app-card w-full bg-amber-1"):
            ui.label("Responsible AI").classes("font-semibold")
            ui.label(
                "AI-generated matches are suggestions and require manual confirmation "
                "with the donor. Food safety and safe handling remain the donor's "
                "responsibility."
            )
        ui.label(
            "Inventory changes are kept in this running app's memory and reset on restart."
        ).classes("text-xs text-grey-7")

    def apply_density(value: str) -> None:
        density_class = (
            "density-compact" if value == "Compact" else "density-comfortable"
        )
        main_shell.classes(
            remove="density-compact density-comfortable",
        )
        main_shell.classes(add=density_class)
        drawer_content.classes(remove="density-compact density-comfortable")
        drawer_content.classes(add=density_class)

    def apply_theme(value: str) -> None:
        if value == "Dark":
            dark_mode.enable()
        else:
            dark_mode.disable()

    def reset_layout() -> None:
        density_picker.value = "Comfortable"
        theme_picker.value = "Light"
        apply_density("Comfortable")
        apply_theme("Light")
        drawer.show()
        ui.notify("Layout restored to defaults.", type="positive")

    drawer_toggle.on_click(drawer.toggle)
    reset_button.on_click(reset_layout)
    density_picker.on_value_change(lambda event: apply_density(event.value))
    theme_picker.on_value_change(lambda event: apply_theme(event.value))


if __name__ == "__main__":
    ui.run(
        title="RE:SOURCE AI | SaveFood",
        host="127.0.0.1",
        port=8080,
        reload=False,
        show=False,
    )
