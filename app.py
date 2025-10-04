"""
Streamlit Food Ordering App
File: streamlit_food_ordering.py

What this file contains:
- A Streamlit single-file app that shows a menu of food items, allows users to add items to a cart,
  view the cart, and checkout by entering name, address and phone number.
- On checkout the order is saved to MongoDB Atlas (orders collection).
- A simple chatbot UI that sends user questions to a chatbot HTTP endpoint (configured via secrets)

How to use (short):
1. Create a MongoDB Atlas cluster and a database named `food_ordering` (or any name).
2. Create a collection named `orders` (it will be created automatically on insert if not present).
3. In Streamlit secrets (or environment variables) set:
   - MONGO_URI: your mongodb connection URI (with user/password) e.g. mongodb+srv://<user>:<pw>@cluster0.../?
   - MONGO_DB: (optional) database name, default 'food_ordering'
   - CHATBOT_API_URL: (optional) URL for your chatbot webhook (n8n will provide it later)
4. Install requirements: pip install -r requirements.txt
   requirements.txt contents included at the end of this file.
5. Run: streamlit run streamlit_food_ordering.py

Notes about secrets:
- st.secrets is preferred for Streamlit Cloud. Locally you can use a secrets.toml in the .streamlit folder or set env vars.
- Example .streamlit/secrets.toml:
  [general]
  MONGO_URI = "mongodb+srv://user:pass@cluster.mongodb.net/?retryWrites=true&w=majority"
  MONGO_DB = "food_ordering"
  CHATBOT_API_URL = "https://your-n8n-instance/webhook/..."

Security: do NOT hardcode credentials in this file.

--- APP CODE ---
"""

import streamlit as st
from pymongo import MongoClient
import requests
from datetime import datetime
import uuid
import os
import re

# ---------------------- Configuration helpers ----------------------

@st.cache_resource
def get_db_client(uri: str):
    return MongoClient(uri)


def get_db():
    # Prefer st.secrets, fall back to environment variables
    mongo_uri = None
    mongo_dbname = None
    try:
        mongo_uri = st.secrets["MONGO_URI"]
        mongo_dbname = st.secrets.get("MONGO_DB", "food_ordering")
    except Exception:
        mongo_uri = os.environ.get("MONGO_URI")
        mongo_dbname = os.environ.get("MONGO_DB", "food_ordering")

    if not mongo_uri:
        return None
    client = get_db_client(mongo_uri)
    return client[mongo_dbname]


# ---------------------- Sample Menu ----------------------
MENU = [
    {"id": "m1", "name": "Margherita Pizza", "price": 8.99, "desc": "Tomato, mozzarella, basil"},
    {"id": "m2", "name": "Veggie Burger", "price": 7.49, "desc": "Grilled veggies, cheese, lettuce"},
    {"id": "m3", "name": "Caesar Salad", "price": 6.50, "desc": "Romaine, parmesan, croutons"},
    {"id": "m4", "name": "French Fries", "price": 3.25, "desc": "Crispy potato fries"},
    {"id": "m5", "name": "Chocolate Brownie", "price": 2.99, "desc": "Warm chocolate fudge"},
]


# ---------------------- Session state helpers ----------------------

def init_session_state():
    if "cart" not in st.session_state:
        st.session_state.cart = {}  # key: item_id -> {item, qty}
    if "last_order_id" not in st.session_state:
        st.session_state.last_order_id = None


def add_to_cart(item_id: str):
    item = next((x for x in MENU if x["id"] == item_id), None)
    if not item:
        return
    cart = st.session_state.cart
    if item_id in cart:
        cart[item_id]["qty"] += 1
    else:
        cart[item_id] = {"item": item, "qty": 1}
    st.session_state.cart = cart
    st.experimental_rerun()


def remove_from_cart(item_id: str):
    cart = st.session_state.cart
    if item_id in cart:
        del cart[item_id]
    st.session_state.cart = cart


def clear_cart():
    st.session_state.cart = {}


# ---------------------- Utility ----------------------

def cart_total():
    total = 0.0
    for v in st.session_state.cart.values():
        total += v["item"]["price"] * v["qty"]
    return round(total, 2)


def format_currency(x):
    return f"${x:,.2f}"


def valid_phone(phone):
    # simple validation: digits and length 7-15
    digits = re.sub(r"\D", "", phone)
    return 7 <= len(digits) <= 15


# ---------------------- Main UI ----------------------

st.set_page_config(page_title="Foodie - Online Ordering", layout="wide")
init_session_state()

st.title("🍽️ Foodie — Order Online")

# Sidebar navigation
page = st.sidebar.radio("Go to", ["Menu", "Cart / Checkout", "Orders (admin)", "Chatbot"])

# Connect to DB (lazy)
db = get_db()
orders_collection = None
if db is not None:
    orders_collection = db.get_collection("orders")

# --- MENU PAGE ---
if page == "Menu":
    st.header("Menu")
    cols = st.columns(3)
    for i, item in enumerate(MENU):
        col = cols[i % 3]
        with col:
            st.subheader(item["name"])
            st.write(item["desc"])
            st.write(format_currency(item["price"]))
            if st.button("Add to cart", key=f"add_{item['id']}"):
                add_to_cart(item["id"])

# --- CART / CHECKOUT PAGE ---
elif page == "Cart / Checkout":
    st.header("Your Cart")
    if not st.session_state.cart:
        st.info("Your cart is empty — go to the Menu and add items!")
    else:
        for item_id, data in st.session_state.cart.items():
            cols = st.columns([4, 1, 1, 1])
            with cols[0]:
                st.write(f"**{data['item']['name']}** — {data['item']['desc']}")
            with cols[1]:
                st.write(f"Qty: {data['qty']}")
            with cols[2]:
                st.write(format_currency(data['item']['price'] * data['qty']))
            with cols[3]:
                if st.button("Remove", key=f"rm_{item_id}"):
                    remove_from_cart(item_id)
                    st.experimental_rerun()

        st.markdown("---")
        st.write(f"**Total: {format_currency(cart_total())}**")

        with st.form("checkout_form"):
            st.header("Checkout")
            name = st.text_input("Name", max_chars=100)
            address = st.text_area("Address")
            phone = st.text_input("Phone number")
            notes = st.text_area("Additional notes (optional)")
            submit = st.form_submit_button("Place order")

            if submit:
                # Basic validation
                if not name or not address or not phone:
                    st.error("Please fill in name, address and phone number.")
                elif not valid_phone(phone):
                    st.error("Please enter a valid phone number.")
                elif not st.session_state.cart:
                    st.error("Your cart is empty.")
                else:
                    order = {
                        "order_id": str(uuid.uuid4()),
                        "name": name,
                        "address": address,
                        "phone": phone,
                        "notes": notes,
                        "items": [
                            {
                                "id": v["item"]["id"],
                                "name": v["item"]["name"],
                                "price": v["item"]["price"],
                                "qty": v["qty"],
                            }
                            for v in st.session_state.cart.values()
                        ],
                        "total": cart_total(),
                        "status": "received",
                        "created_at": datetime.utcnow(),
                    }

                    if orders_collection is not None:
                        try:
                            orders_collection.insert_one(order)
                            st.success(f"Order placed! Your order id: {order['order_id']}")
                            st.session_state.last_order_id = order["order_id"]
                            clear_cart()
                        except Exception as e:
                            st.error(f"Failed to save order to DB: {e}")
                    else:
                        st.warning("No database configured — the order will not be persisted."
                                   " Set MONGO_URI in st.secrets or environment variables.")

# --- ORDERS PAGE (simple admin view) ---
elif page == "Orders (admin)":
    st.header("Orders (admin)")
    if orders_collection is None:
        st.warning("No DB connected. Set MONGO_URI in st.secrets or environment variables.")
    else:
        # simple list of recent orders
        try:
            rows = list(orders_collection.find().sort("created_at", -1).limit(50))
            if not rows:
                st.info("No orders yet.")
            else:
                for r in rows:
                    with st.expander(f"Order {r.get('order_id')} — {r.get('name')} — {r.get('total')}"):
                        st.write(f"Placed: {r.get('created_at')}")
                        st.write(f"Phone: {r.get('phone')}")
                        st.write(f"Address: {r.get('address')}")
                        st.write("Items:")
                        for it in r.get('items', []):
                            st.write(f"- {it.get('name')} x{it.get('qty')} — {format_currency(it.get('price'))}")
                        status = r.get('status', 'received')
                        new_status = st.selectbox("Status", ["received", "preparing", "out_for_delivery", "delivered"], index=["received","preparing","out_for_delivery","delivered"].index(status) if status in ["received","preparing","out_for_delivery","delivered"] else 0, key=f"status_{r.get('_id')}")
                        if st.button("Update status", key=f"upd_{r.get('_id')}"):
                            orders_collection.update_one({"_id": r.get("_id")}, {"$set": {"status": new_status}})
                            st.success("Status updated")
        except Exception as e:
            st.error(f"Failed to read orders: {e}")

# --- CHATBOT PAGE ---
elif page == "Chatbot":
    st.header("Chat with our bot 🤖")
    chatbot_url = None
    try:
        chatbot_url = st.secrets.get("CHATBOT_API_URL")
    except Exception:
        chatbot_url = os.environ.get("CHATBOT_API_URL")

    if not chatbot_url:
        st.info("Chatbot not configured. Set CHATBOT_API_URL in st.secrets or environment variables to enable it.")
        st.text_area("Demo chat (no bot configured)", "You can type questions here once you set up the chatbot endpoint.")
    else:
        if "chat_history" not in st.session_state:
            st.session_state.chat_history = []

        user_input = st.text_input("Ask me anything about the menu, orders or delivery")
        if st.button("Send") and user_input:
            # Display user message
            st.session_state.chat_history.append({"from": "user", "text": user_input})
            # Call chatbot endpoint (expects JSON {"message": "..."} and returns {"reply": "..."})
            try:
                resp = requests.post(chatbot_url, json={"message": user_input}, timeout=10)
                if resp.status_code == 200:
                    data = resp.json()
                    reply = data.get("reply") or data.get("response") or str(data)
                else:
                    reply = f"Chatbot HTTP {resp.status_code}: {resp.text}"
            except Exception as e:
                reply = f"Failed to contact chatbot: {e}"

            st.session_state.chat_history.append({"from": "bot", "text": reply})

        # show history
        for m in st.session_state.get("chat_history", []):
            if m["from"] == "user":
                st.markdown(f"**You:** {m['text']}")
            else:
                st.markdown(f"**Bot:** {m['text']}")


# ---------------------- End of file ----------------------


# ---------------------- requirements.txt (for convenience) ----------------------
# Save the following into requirements.txt
# streamlit
# pymongo
# requests

"""
