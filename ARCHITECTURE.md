# Architecture

## Overview
Twiggy Genie is a chat-based food ordering app. A user chats in plain English.
The AI agent calls tools on the backend over MCP. The backend enforces all safety rules in code.

## Components
- Frontend: React + Vite. Built with `VITE_API_BASE` pointing at the backend.
- Backend: FastAPI app. REST API plus MCP server at `/mcp`.
- Database: PostgreSQL in production, SQLite locally. SQLAlchemy + Alembic-free auto-create.
- AI: Gemini function calling. The agent runs a tool loop and streams SSE.
- Auth: PBKDF2-SHA256 passwords, JWT HS256 (`sub` = user id). Same token for REST and MCP.

## Data model
User, Restaurant, Dish, Cart, CartItem, Order, OrderItem, OrderEvent, Confirmation, ChatSession.

## Safety
All rules live in `backend/app/rules.py` and `backend/app/commerce.py`. They are shared by REST and MCP.
Checks: restaurant open, diet match, allergen exclusion, budget, one restaurant per cart, preview re-check before place.

## Order flow
1. Search restaurants and menus.
2. Add items to cart (one restaurant).
3. Preview order: creates a single-use `Confirmation` row.
4. Place order: consumes the confirmation with a conditional UPDATE. Re-checks open, diet, allergens, cart hash.

## MCP
Eight tools at `/mcp`: search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order, cancel_order.
Bearer auth per request. Agent connects with the user's token.

## Agent
`handle_message` runs the Gemini function-calling loop. It streams `tool_call`, `tool_result`, `message`, `done`, `error`.
`place_order` is blocked unless a pending preview exists from an earlier turn, the confirmation id matches, and the user clearly confirms.

## Deployment
- Backend: Docker on Render, free Postgres.
- Frontend: Vite build deployed to Cloudflare Sites.
- Env: `GEMINI_API_KEY`, `GEMINI_MODEL`, `DATABASE_URL`, `AUTH_SECRET`, `MCP_BASE_URL`, `CORS_ORIGINS`.
