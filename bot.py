import logging
import os
import requests
import sqlite3
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from datetime import datetime
from playwright.async_api import async_playwright

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHANNEL_ID = os.getenv("CHANNEL_ID")
DATABASE_FILE = "games.db"

EPIC_FREE_GAMES_API = (
    "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
    "?locale=pt-BR&country=BR&allowCountries=BR"
)

def format_date(date_string):
    try:
        dt = datetime.fromisoformat(date_string.replace("Z", "+00:00"))

        return dt.strftime("%d/%m às %Hh")

    except Exception:
        return date_string


def get_epic_free_games():
    response = requests.get(EPIC_FREE_GAMES_API, timeout=10)
    response.raise_for_status()

    data = response.json()
    games = data["data"]["Catalog"]["searchStore"]["elements"]

    free_games = []

    for game in games:
        title = game.get("title", "Jogo sem nome")

        if "Mystery Game" in title:
            continue

        price = game.get("price", {}).get("totalPrice", {})
        discount_price = price.get("discountPrice")

        if discount_price != 0:
            continue

        promotions = game.get("promotions")

        if not promotions:
            continue

        current_promotions = promotions.get("promotionalOffers", [])

        if not current_promotions:
            continue

        offer = current_promotions[0]["promotionalOffers"][0]

        start_date = offer.get("startDate", "N/A")
        raw_end_date = offer.get("endDate", "N/A")
        end_date = format_date(raw_end_date)

        slug = game.get("productSlug") or game.get("urlSlug")
        link = (
            f"https://store.epicgames.com/pt-BR/p/{slug}"
            if slug
            else "https://store.epicgames.com/pt-BR/free-games"
        )

        key_images = game.get("keyImages", [])
        image_url = None

        preferred_types = [
            "DieselStoreFrontWide",
            "OfferImageWide",
            "Thumbnail",
            "VaultClosed",
        ]

        for image_type in preferred_types:
            for image in key_images:
                if image.get("type") == image_type:
                    image_url = image.get("url")
                    break

            if image_url:
                break

        free_games.append({
            "title": title,
            "platform": "Epic Games",
            "start_date": start_date,
            "end_date": end_date,
            "link": link,
            "image": image_url
        })

    return free_games

def get_steam_free_games():
    url = "https://store.steampowered.com/api/featuredcategories"

    response = requests.get(url, timeout=10)
    response.raise_for_status()

    data = response.json()

    free_games = []

    specials = data.get("specials", {}).get("items", [])

    for game in specials:
        discount_percent = game.get("discount_percent", 0)

        if discount_percent != 100:
            continue

        title = game.get("name", "Steam Game")

        appid = game.get("id")

        link = f"https://store.steampowered.com/app/{appid}"

        image = game.get("header_image")

        free_games.append({
            "title": title,
            "platform": "Steam",
            "end_date": "Tempo limitado",
            "link": link,
            "image": image
        })

    return free_games

def get_gog_free_games():
    url = "https://www.gog.com/games/ajax/filtered?mediaType=game&price=discounted&sort=popularity&page=1"

    response = requests.get(url, timeout=10)
    response.raise_for_status()

    data = response.json()

    free_games = []

    products = data.get("products", [])

    for game in products:
        title = game.get("title", "GOG Game")
        price = game.get("price", {})

        final_amount = price.get("finalAmount")

        if final_amount != "0":
            continue

        slug = game.get("slug")
        link = f"https://www.gog.com/game/{slug}" if slug else "https://www.gog.com/games"

        image = game.get("image")
        if image and image.startswith("//"):
            image = "https:" + image

        free_games.append({
            "title": title,
            "platform": "GOG",
            "end_date": "Tempo limitado",
            "link": link,
            "image": image
        })


    return free_games

def get_gamerpower_free_games():
    url = "https://www.gamerpower.com/api/giveaways"

    response = requests.get(url, timeout=15)
    response.raise_for_status()

    data = response.json()

    free_games = []

    for item in data:
        title = item.get("title", "Giveaway")
        platform = item.get("platforms", "GamerPower")
        giveaway_type = item.get("type", "").lower()

        allowed_platforms = [
            "Steam",
            "GOG",
            "Ubisoft",
            "Origin"
        ]

        if not any(p in platform for p in allowed_platforms):
            continue

        if giveaway_type != "game":
            continue

        link = item.get("open_giveaway_url") or item.get("gamerpower_url")
        image = item.get("image") or item.get("thumbnail")

        free_games.append({
            "title": title,
            "platform": f"GamerPower / {platform}",
            "end_date": item.get("end_date", "Tempo limitado"),
            "link": link,
            "image": image
        })

    return free_games

def find_game_image(game_title):
    try:
        url = "https://store.steampowered.com/api/storesearch"
        params = {
            "term": game_title,
            "cc": "BR",
            "l": "portuguese"
        }

        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()

        data = response.json()
        items = data.get("items", [])

        if not items:
            return None

        appid = items[0].get("id")

        if not appid:
            return items[0].get("tiny_image")

        return f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg"

    except Exception as error:
        logging.error(f"Erro ao buscar imagem: {error}")
        return None

async def get_prime_free_games_auto():
    free_games = []

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                executable_path="/usr/bin/chromium-browser",
                headless=True
            )

            page = await browser.new_page()

            await page.goto(
                "https://gaming.amazon.com/home",
                wait_until="networkidle"
            )

            await page.wait_for_timeout(10000)

            try:
                await page.click("text=Dismiss", timeout=5000)
            except:
                pass

            images = await page.query_selector_all("img")

            for img in images:
                title = await img.get_attribute("alt")
                image = await img.get_attribute("src")

                link = "https://gaming.amazon.com/home"

                try:
                    href_value = await img.evaluate("""
                        element => {
                            let current = element;

                            for (let i = 0; i < 8; i++) {
                                if (!current) break;

                                if (current.tagName && current.tagName.toLowerCase() === 'a') {
                                    return current.href;
                                }

                                const parentLink = current.querySelector
                                    ? current.querySelector('a')
                                    : null;

                                if (parentLink && parentLink.href) {
                                    return parentLink.href;
                                }

                                current = current.parentElement;
                            }

                            return null;
                        }
                    """)

                    if href_value:
                        link = href_value

                except:
                    pass

                if not title or not image:
                    continue

                ignored_words = [
                    "logo",
                    "Image of",
                    "game logo",
                    "monster",
                    "terrifying"
                ]

                if any(word.lower() in title.lower() for word in ignored_words):
                    continue

                free_games.append({
                    "title": title,
                    "platform": "Prime Gaming",
                    "end_date": "Tempo limitado",
                    "link": "https://gaming.amazon.com/home",
                    "image": image
                })

            await browser.close()

    except Exception as error:
        logging.error(f"Erro no Prime Gaming: {error}")
        return free_games
    
    return free_games


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎮 Bem-vindo ao PixelDrop.gg!\n\n"
        "Eu te mostro jogos grátis da Steam, Epic, Prime Gaming e outras plataformas.\n\n"
        "Use /free para ver os jogos grátis de hoje."
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📌 Comandos disponíveis:\n\n"
        "/start - Iniciar o bot\n"
        "/free - Ver jogos grátis\n"
        "/epic - Ver jogos grátis da Epic Games\n"
        "/help - Ajuda"
    )


async def free_games(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await epic_games(update, context)


async def epic_games(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🔎 Buscando jogos grátis da Epic Games...")

    try:
        games = get_epic_free_games() + get_steam_free_games() + get_gog_free_games()

        if not games:
            await update.message.reply_text(
                "😕 Nenhum jogo grátis ativo encontrado na Epic agora."
            )
            return

        message = "🎁 Jogos grátis na Epic Games:\n\n"

        for game in games:
            message += (
                f"🎮 {game['title']}\n"
                f"🕹 Plataforma: {game['platform']}\n"
                f"💸 Preço: GRÁTIS\n"
                f"⏰ Até: {game['end_date']}\n"
                f"🔗 {game['link']}\n\n"
            )

        await update.message.reply_text(message)

    except Exception as error:
        logging.error(f"Erro no comando /epic: {error}")

        await update.message.reply_text(
            "❌ Erro ao buscar jogos da Epic.\n\n"
            f"Detalhes: {error}"
        )

async def test_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await context.bot.send_message(
        chat_id=CHANNEL_ID,
        text="🔥 PixelDrop.gg conectado ao canal com sucesso!"
    )

    await update.message.reply_text("✅ Mensagem enviada para o canal!")

def init_db():
    conn = sqlite3.connect(DATABASE_FILE)
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS sent_games (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game_id TEXT UNIQUE NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    conn.commit()
    conn.close()


def game_already_sent(game_id):
    conn = sqlite3.connect(DATABASE_FILE)
    cursor = conn.cursor()

    cursor.execute(
        "SELECT 1 FROM sent_games WHERE game_id = ?",
        (game_id,)
    )

    result = cursor.fetchone()
    conn.close()

    return result is not None


def save_sent_game(game_id):
    conn = sqlite3.connect(DATABASE_FILE)
    cursor = conn.cursor()

    cursor.execute(
        "INSERT OR IGNORE INTO sent_games (game_id) VALUES (?)",
        (game_id,)
    )

    conn.commit()
    conn.close()

async def auto_post_free_games(context: ContextTypes.DEFAULT_TYPE):

    prime_games = await get_prime_free_games_auto()
    games = []

    try:
        games += get_epic_free_games()
    except Exception as error:
        logging.error(f"Erro Epic Games: {error}")

    try:
        games += get_steam_free_games()
    except Exception as error:
        logging.error(f"Erro Steam: {error}")

    try:
        games += get_gog_free_games()
    except Exception as error:
        logging.error(f"Erro GOG: {error}")

    try:
        games += get_gamerpower_free_games()
    except Exception as error:
        logging.error(f"Erro GamePower: {error}")

    try:
        prime_games = await get_prime_free_games_auto()
        
        if prime_games:
            games += prime_games

    except Exception as error:
        logging.error(f"Erro Prime Gaming: {error}")

    for game in games:
        game_id = f"{game['platform']}:{game['title']}:{game['end_date']}"

        if game_already_sent(game_id):
            continue

        message = (
            "🎁 FREE DROP DETECTADO\n\n"
            f"🎮 <b>{game['title']}</b>\n"
            f"🏪 {game['platform']}\n"
            "💸 <b>100% GRÁTIS</b>\n"
            f"⏰ Disponível até: <b>{game['end_date']}</b>"
        )

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🎮 Resgatar agora", url=game["link"])]
        ])

        if game.get("image"):
            await context.bot.send_photo(
                chat_id=CHANNEL_ID,
                photo=game["image"],
                parse_mode="HTML",
                caption=message,
                reply_markup=keyboard
            )
        else:
            await context.bot.send_message(
                chat_id=CHANNEL_ID,
                text=message,
                parse_mode="HTML",
                reply_markup=keyboard
            )

        save_sent_game(game_id)



def main():
    init_db()
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN não encontrado no arquivo .env")
    
    if not CHANNEL_ID:
        raise ValueError("CHANNEL_ID não encontrado no arquivo .env")

    app = (
    ApplicationBuilder()
    .token(BOT_TOKEN)
    .connect_timeout(30)
    .read_timeout(30)
    .write_timeout(30)
    .pool_timeout(30)
    .build()
)

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("free", free_games))
    app.add_handler(CommandHandler("epic", epic_games))
    app.add_handler(CommandHandler("testchannel", test_channel))

    logging.info("🚀 PixelDrop.gg bot rodando...")

    app.job_queue.run_once(auto_post_free_games, when=5)
    app.job_queue.run_repeating(auto_post_free_games, interval=300, first=300)

    app.run_polling()


if __name__ == "__main__":
    main()
