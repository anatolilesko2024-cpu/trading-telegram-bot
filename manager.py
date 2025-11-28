from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters
from telegram.error import Conflict
import logging
import asyncio
import os
from dotenv import load_dotenv

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Получение токена из переменных окружения
TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN')

if not TELEGRAM_TOKEN:
    logger.error("TELEGRAM_TOKEN не найден в переменных окружения!")
    raise ValueError("TELEGRAM_TOKEN не установлен")

# ---- СИСТЕМА 6 СТУПЕНЕЙ ----
class TradingManager:
    def __init__(self):
        self.payout = 0.92
        # ПРОЦЕНТЫ ДЛЯ 6 СТУПЕНЕЙ
        self.percentages = [0.0128, 0.0269, 0.0563, 0.1178, 0.2465, 0.5397]
        self.reset()
        
    def reset(self):
        self.initial_balance = 0
        self.current_balance = 0
        self.current_step = 0
        self.current_bet = 0
        self.is_active = False
        self.total_profit = 0  # ОБЩАЯ ПРИБЫЛЬ ПО ФАКТУ
        self.total_invested = 0
        self.win_count = 0
        self.loss_count = 0
        self.consecutive_wins = 0
        self.consecutive_losses = 0
        self.waiting_for_balance = False
        self.waiting_for_percentage = False
        self.total_deposited = 0  # ОБЩАЯ СУММА ДЕПОЗИТОВ
    
    def calculate_steps(self, balance):
        """Рассчитывает ступени от текущего баланса"""
        try:
            steps = [round(balance * percent, 2) for percent in self.percentages]
            
            total = sum(steps)
            if abs(total - balance) > 0.01:
                difference = balance - total
                steps[-1] = round(steps[-1] + difference, 2)
            
            return steps
        except Exception as e:
            logger.error(f"Ошибка расчета ступеней: {e}")
            return []
    
    def initialize(self, balance):
        """Инициализация системы"""
        try:
            if balance < 1:
                raise ValueError("Баланс должен быть не менее 1$")
            if balance > 10000:
                raise ValueError("Баланс не может превышать 10000$")
                
            self.reset()
            self.initial_balance = balance
            self.current_balance = balance
            self.total_deposited = balance  # УЧИТЫВАЕМ ПЕРВЫЙ ДЕПОЗИТ
            self.is_active = True
            self.waiting_for_balance = False
            
            steps = self.calculate_steps(balance)
            if not steps:
                raise ValueError("Ошибка расчета ступеней")
                
            self.current_bet = steps[0]
            
            logger.info(f"Система инициализирована с балансом: {balance}$")
            return {
                'initial_balance': balance,
                'first_bet': self.current_bet,
                'all_steps': steps
            }
        except Exception as e:
            logger.error(f"Ошибка инициализации системы: {e}")
            raise
    
    def place_bet(self):
        """Размещение текущей ставки"""
        try:
            if self.current_bet > self.current_balance:
                actual_bet = self.current_balance
                self.current_balance = 0
                return True, f"⚡ СТАВКА ВСЕГО БАЛАНСА: {actual_bet}$"
            
            self.current_balance -= self.current_bet
            self.total_invested += self.current_bet
            return True, f"✅ Ставка {self.current_bet}$ размещена"
        except Exception as e:
            logger.error(f"Ошибка размещения ставки: {e}")
            return False, f"❌ Ошибка размещения ставки: {e}"
    
    def process_win(self, profit_percent=92):
        """Обработка выигрыша - ПРАВИЛЬНЫЙ РАСЧЕТ ПРИБЫЛИ"""
        try:
            # РАСЧЕТ ПРИБЫЛИ ОТ ЭТОЙ СДЕЛКИ
            profit_amount = self.current_bet * (profit_percent / 100)
            total_return = self.current_bet + profit_amount
            
            # ОБНОВЛЯЕМ БАЛАНС
            self.current_balance += total_return
            
            # УЧИТЫВАЕМ ПРИБЫЛЬ ПО ФАКТУ
            self.total_profit += profit_amount
            
            self.win_count += 1
            self.consecutive_wins += 1
            self.consecutive_losses = 0
            
            # СБРАСЫВАЕМ СИСТЕМУ НА 1 СТУПЕНЬ
            self.current_step = 0
            steps = self.calculate_steps(self.current_balance)
            self.current_bet = steps[0] if steps else 0
            
            logger.info(f"Выигрыш: +{profit_amount:.2f}$, баланс: {self.current_balance:.2f}$")
            
            return {
                'profit': round(profit_amount, 2),
                'total_return': round(total_return, 2),
                'new_balance': round(self.current_balance, 2),
                'net_profit': round(self.total_profit, 2),  # ОБЩАЯ ПРИБЫЛЬ
                'next_bet': self.current_bet,
                'series_result': f"✅ Выигрыш! Система сброшена на 1 ступень."
            }
        except Exception as e:
            logger.error(f"Ошибка обработки выигрыша: {e}")
            raise
    
    def process_loss(self):
        """Обработка проигрыша - ПРАВИЛЬНЫЙ РАСЧЕТ УБЫТКОВ"""
        try:
            # ПРИ ПРОИГРЫШЕ МЫ ТЕРЯЕМ ТЕКУЩУЮ СТАВКУ
            loss_amount = self.current_bet
            
            self.loss_count += 1
            self.consecutive_losses += 1
            self.consecutive_wins = 0
            
            # УЧИТЫВАЕМ УБЫТОК В ОБЩЕЙ ПРИБЫЛИ
            self.total_profit -= loss_amount
            
            self.current_step += 1
            
            if self.current_step >= 6:
                result = {
                    'loss_amount': loss_amount,
                    'new_balance': round(self.current_balance, 2),
                    'series_result': "💀 ДОСТИГНУТ МАКСИМУМ 6 СТУПЕНЕЙ! СИСТЕМА СБРОШЕНА.",
                    'next_bet': 0
                }
                self.current_step = 0
                if self.current_balance > 0:
                    steps = self.calculate_steps(self.current_balance)
                    self.current_bet = steps[0] if steps else 0
                    result['next_bet'] = self.current_bet
                else:
                    result['next_bet'] = 0
                    result['series_result'] = "💀 БАЛАНС ОБНУЛЕН! СИСТЕМА ЗАВЕРШЕНA."
                
                logger.warning("Достигнут максимум ступеней, система сброшена")
                return result
            
            # ПЕРЕХОД НА СЛЕДУЮЩУЮ СТУПЕНЬ
            steps = self.calculate_steps(self.initial_balance)
            self.current_bet = steps[self.current_step] if steps else 0
            
            logger.info(f"Проигрыш: -{loss_amount:.2f}$, баланс: {self.current_balance:.2f}$")
            
            return {
                'loss_amount': loss_amount,
                'current_step': self.current_step + 1,
                'next_bet': self.current_bet,
                'new_balance': round(self.current_balance, 2),
                'net_profit': round(self.total_profit, 2),  # ОБЩАЯ ПРИБЫЛЬ
                'series_result': f"➡️ Переход на ступень {self.current_step + 1}/6"
            }
        except Exception as e:
            logger.error(f"Ошибка обработки проигрыша: {e}")
            raise
    
    def get_stats(self):
        """Получение статистики - ПРАВИЛЬНЫЙ РАСЧЕТ"""
        total_trades = self.win_count + self.loss_count
        win_rate = (self.win_count / total_trades * 100) if total_trades > 0 else 0
        
        # РАСЧЕТ РЕАЛЬНОЙ ПРИБЫЛИ
        # Общая прибыль = текущий баланс - общая сумма депозитов
        # ИЛИ можно использовать накопленную прибыль self.total_profit
        real_profit = self.total_profit
        
        # РОСТ БАЛАНСА В %
        growth_percent = ((self.current_balance - self.initial_balance) / self.initial_balance * 100) if self.initial_balance > 0 else 0
        
        return {
            'current_step': self.current_step + 1,
            'max_steps': 6,
            'current_bet': self.current_bet,
            'balance': round(self.current_balance, 2),
            'initial_balance': self.initial_balance,
            'total_profit': round(real_profit, 2),  # РЕАЛЬНАЯ ПРИБЫЛЬ
            'total_deposited': self.total_deposited,
            'growth_percent': round(growth_percent, 1),
            'win_rate': round(win_rate, 1),
            'total_trades': total_trades,
            'win_count': self.win_count,
            'loss_count': self.loss_count,
            'consecutive_wins': self.consecutive_wins,
            'consecutive_losses': self.consecutive_losses,
            'is_active': self.is_active,
            'waiting_for_balance': self.waiting_for_balance,
            'waiting_for_percentage': self.waiting_for_percentage
        }

# Глобальный экземпляр менеджера
trading_manager = TradingManager()

# Настройки бота
active_message_id = None

# ---- УПРАВЛЕНИЕ СООБЩЕНИЯМИ ----
async def delete_previous_message(context, chat_id):
    """Удаляет предыдущее активное сообщение"""
    global active_message_id
    if active_message_id:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=active_message_id)
            active_message_id = None
        except Exception as e:
            logger.warning(f"Не удалось удалить сообщение: {e}")

async def send_persistent_message(context, chat_id, text, reply_markup=None, parse_mode=None):
    """Отправляет постоянное сообщение"""
    global active_message_id
    
    try:
        await delete_previous_message(context, chat_id)
        
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )
        active_message_id = msg.message_id
        return active_message_id
        
    except Exception as e:
        logger.error(f"Ошибка отправки сообщения: {e}")
        return None

async def send_temp_message(context, chat_id, text, reply_markup=None, parse_mode=None, delay_delete=3):
    """Отправляет временное сообщение"""
    try:
        msg = await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )
        
        if delay_delete > 0:
            await asyncio.sleep(delay_delete)
            await context.bot.delete_message(chat_id=chat_id, message_id=msg.message_id)
            
    except Exception as e:
        logger.error(f"Ошибка отправки временного сообщения: {e}")

# ---- ГЛАВНОЕ МЕНЮ ----
async def show_main_menu(context, chat_id, additional_text=""):
    """Показывает главное меню"""
    menu_keyboard = [
        ["🎯 Начать торговлю", "📊 Моя статистика"],
        ["🔄 Сброс торговли", "🔙 Вернуться к торговле"],
        ["ℹ️ Помощь"]
    ]
    
    reply_markup = ReplyKeyboardMarkup(menu_keyboard, resize_keyboard=True, one_time_keyboard=False)
    
    menu_text = "🎮 *ГЛАВНОЕ МЕНЮ ТРЕЙДИНГ МЕНЕДЖЕРА*\n\n" + additional_text
    
    await send_persistent_message(context, chat_id, menu_text, reply_markup, parse_mode="Markdown")

async def show_welcome(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Приветственное сообщение при запуске"""
    chat_id = update.effective_chat.id
    
    welcome_text = (
        "🤖 *Управление сделками по системе 6 ступеней*\n\n"
        "📊 *Точная статистика:*\n"
        "• Реальная прибыль по факту\n"
        "• Учет всех сделок\n"
        "• Расчет баланса\n\n"
        "🚀 *Готовы начать?*"
    )
    
    await show_main_menu(context, chat_id, welcome_text)


# ---- СТАТИСТИКА ----
async def show_statistics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показывает статистику торговли - ПРАВИЛЬНЫЙ РАСЧЕТ"""
    chat_id = update.effective_chat.id
    
    stats = trading_manager.get_stats()
    
    status_icon = "🟢" if stats['is_active'] else "🔴"
    profit_icon = "📈" if stats['total_profit'] >= 0 else "📉"
    
    stats_text = (
        f"{status_icon} *ДЕТАЛЬНАЯ СТАТИСТИКА*\n\n"
        f"💰 *Текущий баланс:* `{stats['balance']:.2f}$`\n"
        f"💳 *Начальный депозит:* `{stats['initial_balance']:.2f}$`\n"
        f"{profit_icon} *Реальная прибыль:* `{stats['total_profit']:.2f}$`\n"
        f"📊 *Рост баланса:* `{stats['growth_percent']}%`\n\n"
        
        f"🎯 *Текущая ставка:* `{stats['current_bet']:.2f}$`\n"
        f"📈 *Ступень:* `{stats['current_step']}/{stats['max_steps']}`\n\n"
        
        f"📊 *Торговая статистика:*\n"
        f"• Всего сделок: `{stats['total_trades']}`\n"
        f"• Выигрыши: `{stats['win_count']}`\n"
        f"• Проигрыши: `{stats['loss_count']}`\n"
        f"• Винрейт: `{stats['win_rate']}%`\n"
        f"• Серия побед: `{stats['consecutive_wins']}`\n"
        f"• Серия поражений: `{stats['consecutive_losses']}`\n\n"
        
        f"🔧 *Статус:* `{'АКТИВНА' if stats['is_active'] else 'НЕАКТИВНА'}`"
    )
    
    back_keyboard = [["📋 Главное меню"]]
    reply_markup = ReplyKeyboardMarkup(back_keyboard, resize_keyboard=True, one_time_keyboard=True)
    
    await send_persistent_message(context, chat_id, stats_text, reply_markup, parse_mode="Markdown")

# ---- НАЧАЛО ТОРГОВЛИ ----
async def start_trading(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Начало торговли"""
    chat_id = update.effective_chat.id
    
    if trading_manager.is_active:
        await send_temp_message(context, chat_id, "⚠️ *Торговля уже активна!*", parse_mode="Markdown")
        await show_trading_interface(context, chat_id)
        return
    
    await send_persistent_message(
        context, 
        chat_id,
        "💳 *ВВЕДИТЕ НАЧАЛЬНЫЙ БАЛАНС:*\n\n"
        "Пример: `100$` или просто `100`\n"
        "Минимум: `1$`\nМаксимум: `10000$`",
        reply_markup=ReplyKeyboardMarkup([["📋 Главное меню"]], resize_keyboard=True),
        parse_mode="Markdown"
    )
    
    trading_manager.waiting_for_balance = True

async def show_trading_interface(context, chat_id):
    """Показывает интерфейс торговли"""
    stats = trading_manager.get_stats()
    
    trade_keyboard = [
        ["✅ Подтвердить ставку", "📊 Статистика"],
        ["🔄 Сброс торговли", "📋 Главное меню"]
    ]
    
    reply_markup = ReplyKeyboardMarkup(trade_keyboard, resize_keyboard=True, one_time_keyboard=False)
    
    trade_text = (
        f"🎯 *ИНТЕРФЕЙС ТОРГОВЛИ*\n\n"
        f"💰 Баланс: `{stats['balance']:.2f}$`\n"
        f"💎 Прибыль: `{stats['total_profit']:.2f}$`\n"
        f"🎪 Текущая ставка: `{stats['current_bet']:.2f}$`\n"
        f"📈 Ступень: `{stats['current_step']}/{stats['max_steps']}`\n\n"
        f"*Выберите действие:*"
    )
    
    await send_persistent_message(context, chat_id, trade_text, reply_markup, parse_mode="Markdown")

# ---- СБРОС ТОРГОВЛИ ----
async def reset_trading(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Сброс торговли"""
    chat_id = update.effective_chat.id
    
    trading_manager.reset()
    
    await send_temp_message(
        context,
        chat_id,
        "🔄 *ТОРГОВЛЯ СБРОШЕНА!*\n\n"
        "Все данные очищены. Можете начать заново.",
        parse_mode="Markdown"
    )
    
    await show_main_menu(context, chat_id, "✨ *Торговля сброшена. Готовы начать заново?*")

# ---- ВОЗВРАТ К ТОРГОВЛЕ ----
async def return_to_trading(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Возврат к активной торговле"""
    chat_id = update.effective_chat.id
    
    if not trading_manager.is_active:
        await send_temp_message(context, chat_id, "⚠️ *Торговля не активна! Сначала начните торговлю.*", parse_mode="Markdown")
        await show_main_menu(context, chat_id)
        return
    
    await show_trading_interface(context, chat_id)

# ---- ПОМОЩЬ ----
async def show_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показывает справку"""
    chat_id = update.effective_chat.id
    
    help_text = (
        "ℹ️ *ПОМОЩЬ ПО ТРЕЙДИНГ МЕНЕДЖЕРУ*\n\n"
        "🎯 *Точный расчет статистики:*\n"
        "• 💰 Прибыль считается по факту каждой сделки\n"
        "• 📈 Учитываются все выигрыши и проигрыши\n"
        "• 💸 Баланс обновляется в реальном времени\n\n"
        
        "📊 *Процентное распределение:*\n"
        "• Ступень 1: 1.28%\n"
        "• Ступень 2: 2.69%\n" 
        "• Ступень 3: 5.63%\n"
        "• Ступень 4: 11.78%\n"
        "• Ступень 5: 24.65%\n"
        "• Ступень 6: 53.97%\n\n"
        
        
    )
    
    back_keyboard = [["📋 Главное меню"]]
    reply_markup = ReplyKeyboardMarkup(back_keyboard, resize_keyboard=True, one_time_keyboard=True)
    
    await send_persistent_message(context, chat_id, help_text, reply_markup, parse_mode="Markdown")

# ---- ГЛАВНЫЙ ОБРАБОТЧИК СООБЩЕНИЙ ----
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик всех сообщений"""
    chat_id = update.effective_chat.id
    text = update.message.text

    try:
        await update.message.delete()
    except:
        pass

    logger.info(f"Получено сообщение: {text}")

    # ---- ВОЗВРАТ В ГЛАВНОЕ МЕНЮ ----
    if text == "📋 Главное меню":
        trading_manager.waiting_for_balance = False
        trading_manager.waiting_for_percentage = False
        await show_main_menu(context, chat_id, "🔙 *Возврат в главное меню*")
        return

    # ---- ОБРАБОТКА БАЛАНСА ----
    if trading_manager.waiting_for_balance:
        try:
            balance_text = text.replace('$', '').replace(',', '.').strip()
            initial_balance = float(balance_text)
            
            if initial_balance < 1:
                await send_temp_message(context, chat_id, "❌ *Баланс должен быть не менее 1$. Введи снова:*", parse_mode="Markdown")
                return
            if initial_balance > 10000:
                await send_temp_message(context, chat_id, "❌ *Баланс не может превышать 10000$. Введи снова:*", parse_mode="Markdown")
                return
            
            result = trading_manager.initialize(initial_balance)
            
            await send_persistent_message(
                context,
                chat_id,
                f"🎯 *СИСТЕМА АКТИВИРОВАНА!*\n\n"
                f"💼 Начальный депозит: `{initial_balance:.2f}$`\n"
                f"🎪 Первая ступень: `{result['first_bet']:.2f}$`\n\n"
                f"📊 Распределение по ступеням:\n"
                f"1. {result['all_steps'][0]:.2f}$ (1.3%)\n"
                f"2. {result['all_steps'][1]:.2f}$ (2.7%)\n"
                f"3. {result['all_steps'][2]:.2f}$ (5.6%)\n"
                f"4. {result['all_steps'][3]:.2f}$ (11.8%)\n"
                f"5. {result['all_steps'][4]:.2f}$ (24.6%)\n"
                f"6. {result['all_steps'][5]:.2f}$ (54.0%)\n\n"
                f"💰 *Начальная прибыль:* `0.00$`",
                parse_mode="Markdown"
            )
            
            await asyncio.sleep(2)
            
            bet_keyboard = [["✅ Подтвердить ставку"], ["📋 Главное меню"]]
            reply_markup = ReplyKeyboardMarkup(bet_keyboard, resize_keyboard=True, one_time_keyboard=True)
            
            await send_persistent_message(
                context, 
                chat_id,
                f"🎰 *ГОТОВЫ К СДЕЛКЕ?*\n\n💎 Сумма: `{result['first_bet']:.2f}$`\n📈 Ступень: `1/6`\n💵 Баланс: `{initial_balance:.2f}$`",
                reply_markup,
                parse_mode="Markdown"
            )
            
        except ValueError as e:
            await send_temp_message(context, chat_id, f"❌ *Ошибка: {e}*", parse_mode="Markdown")
        return

    # ---- ОБРАБОТКА ПРОЦЕНТА ----
    if trading_manager.waiting_for_percentage:
        try:
            percent_text = text.replace('%', '').replace(',', '.').strip()
            profit_percent = float(percent_text)
            
            if profit_percent <= 0 or profit_percent > 100:
                await send_temp_message(context, chat_id, "❌ *Процент должен быть от 1% до 100%. Введи снова:*", parse_mode="Markdown")
                return
            
            result = trading_manager.process_win(profit_percent)
            trading_manager.waiting_for_percentage = False
            
            await send_temp_message(
                context,
                chat_id,
                f"🟢 *СДЕЛКА ЗАКРЫТА В ПЛЮС!* 🟢\n\n"
                f"💎 Прибыль от сделки: `+{result['profit']:.2f}$`\n"
                f"📊 Доходность: `{profit_percent}%`\n"
                f"💵 Новый баланс: `{result['new_balance']:.2f}$`\n"
                f"📈 Общая прибыль: `{result['net_profit']:.2f}$`\n"
                f"🔄 {result['series_result']}",
                parse_mode="Markdown",
                delay_delete=5
            )
            
            await asyncio.sleep(2)
            
            bet_keyboard = [["✅ Подтвердить ставку"], ["📋 Главное меню"]]
            reply_markup = ReplyKeyboardMarkup(bet_keyboard, resize_keyboard=True, one_time_keyboard=True)
            
            await send_persistent_message(
                context, 
                chat_id,
                f"🔄 *ПРОДОЛЖАЕМ СИСТЕМУ?*\n\n💎 Следующая ставка: `{result['next_bet']:.2f}$`\n💰 Общая прибыль: `{result['net_profit']:.2f}$`",
                reply_markup,
                parse_mode="Markdown"
            )
            
        except ValueError:
            await send_temp_message(context, chat_id, "❌ *Введи корректный процент (например: 92):*", parse_mode="Markdown")
        return

    # ---- ОБРАБОТКА КНОПОК ГЛАВНОГО МЕНЮ ----
    if text == "🎯 Начать торговлю":
        await start_trading(update, context)

    elif text == "📊 Моя статистика":
        await show_statistics(update, context)

    elif text == "🔄 Сброс торговли":
        await reset_trading(update, context)

    elif text == "🔙 Вернуться к торговле":
        await return_to_trading(update, context)

    elif text == "ℹ️ Помощь":
        await show_help(update, context)

    # ---- ОБРАБОТКА ТОРГОВЛИ ----
    elif text == "✅ Подтвердить ставку":
        success, message = trading_manager.place_bet()
        
        if success:
            stats = trading_manager.get_stats()
            
            result_keyboard = [["🟢 WIN", "🔴 LOSE"], ["📋 Главное меню"]]
            reply_markup = ReplyKeyboardMarkup(result_keyboard, resize_keyboard=True, one_time_keyboard=True)
            
            await send_persistent_message(
                context,
                chat_id,
                f"📊 *СТАВКА РАЗМЕЩЕНА!*\n\n"
                f"💎 Сумма: `{stats['current_bet']:.2f}$`\n"
                f"📈 Ступень: `{stats['current_step']}/6`\n"
                f"💰 Текущая прибыль: `{stats['total_profit']:.2f}$`\n\n"
                f"*Выберите результат сделки:*",
                reply_markup,
                parse_mode="Markdown"
            )
        else:
            await send_temp_message(context, chat_id, f"❌ {message}", parse_mode="Markdown")

    elif text == "🟢 WIN":
        win_keyboard = [["✅ 92%", "📝 Другой %"], ["📋 Главное меню"]]
        reply_markup = ReplyKeyboardMarkup(win_keyboard, resize_keyboard=True, one_time_keyboard=True)
        
        await send_persistent_message(
            context,
            chat_id,
            f"📈 *ДОХОДНОСТЬ СДЕЛКИ*\n\n"
            f"💎 Ставка: `{trading_manager.current_bet:.2f}$`\n"
            f"💡 Стандартная доходность: `92%`\n"
            f"💰 Текущая прибыль: `{trading_manager.total_profit:.2f}$`\n\n"
            f"*Выберите вариант:*",
            reply_markup,
            parse_mode="Markdown"
        )

    elif text == "✅ 92%":
        result = trading_manager.process_win(92)
        
        await send_temp_message(
            context,
            chat_id,
            f"🟢 *СДЕЛКА ЗАКРЫТА В ПЛЮС!* 🟢\n\n"
            f"💎 Прибыль от сделки: `+{result['profit']:.2f}$`\n"
            f"📊 Доходность: `92%`\n"
            f"💵 Новый баланс: `{result['new_balance']:.2f}$`\n"
            f"📈 Общая прибыль: `{result['net_profit']:.2f}$`\n"
            f"🔄 {result['series_result']}",
            parse_mode="Markdown",
            delay_delete=5
        )
        
        await asyncio.sleep(2)
        
        bet_keyboard = [["✅ Подтвердить ставку"], ["📋 Главное меню"]]
        reply_markup = ReplyKeyboardMarkup(bet_keyboard, resize_keyboard=True, one_time_keyboard=True)
        
        await send_persistent_message(
            context, 
            chat_id,
            f"🔄 *ПРОДОЛЖАЕМ СИСТЕМУ?*\n\n💎 Следующая ставка: `{result['next_bet']:.2f}$`\n💰 Общая прибыль: `{result['net_profit']:.2f}$`",
            reply_markup,
            parse_mode="Markdown"
        )

    elif text == "📝 Другой %":
        trading_manager.waiting_for_percentage = True
        await send_persistent_message(
            context,
            chat_id,
            "📈 *УКАЖИТЕ РЕАЛЬНЫЙ ПРОЦЕНТ ДОХОДА:*\n(например: `85` для 85%)\n\n"
            "💰 *Текущая прибыль:* " + f"`{trading_manager.total_profit:.2f}$`\n\n"
            "📋 *Или вернитесь в меню:*",
            reply_markup=ReplyKeyboardMarkup([["📋 Главное меню"]], resize_keyboard=True),
            parse_mode="Markdown"
        )

    elif text == "🔴 LOSE":
        result = trading_manager.process_loss()
        
        stats = trading_manager.get_stats()
        
        await send_persistent_message(
            context,
            chat_id,
            f"🔴 *СДЕЛКА ЗАКРЫТА В МИНУС!* 🔴\n\n"
            f"💸 Потеря: `{result['loss_amount']:.2f}$`\n"
            f"📉 Ступень: `{stats['current_step']-1}/6` → `{stats['current_step']}/6`\n"
            f"💵 Баланс: `{result['new_balance']:.2f}$`\n"
            f"📈 Общая прибыль: `{result['net_profit']:.2f}$`\n"
            f"🔄 {result['series_result']}",
            parse_mode="Markdown"
        )
        
        await asyncio.sleep(2)
        
        bet_keyboard = [["✅ Подтвердить ставку"], ["📋 Главное меню"]]
        reply_markup = ReplyKeyboardMarkup(bet_keyboard, resize_keyboard=True, one_time_keyboard=True)
        
        await send_persistent_message(
            context, 
            chat_id,
            f"🔄 *ПРОДОЛЖАЕМ СИСТЕМУ?*\n\n💎 Следующая ставка: `{result['next_bet']:.2f}$`\n💰 Общая прибыль: `{result['net_profit']:.2f}$`",
            reply_markup,
            parse_mode="Markdown"
        )

    elif text == "📊 Статистика":
        await show_statistics(update, context)

# ---- ОБРАБОТЧИК ОШИБОК ----
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик ошибок"""
    error = context.error
    logger.error(f"⚠️ Произошла ошибка: {error}")
    
    if isinstance(error, Conflict):
        logger.warning("⚠️ Обнаружен конфликт: другой экземпляр бота уже запущен")
        logger.info("🔄 Попытка восстановить работу через 10 секунд...")
        await asyncio.sleep(10)

# ---- ЗАПУСК БОТА ----
async def post_init(app):
    """Инициализация после запуска"""
    logger.info("✅ Трейдинг менеджер запущен и готов к работе!")

if __name__ == "__main__":
    logger.info("Запуск трейдинг менеджера...")
    
    try:
        app = ApplicationBuilder().token(TELEGRAM_TOKEN).post_init(post_init).build()
        
        # Добавляем обработчик ошибок
        app.add_error_handler(error_handler)
        
        # Команды
        app.add_handler(CommandHandler("start", show_welcome))
        app.add_handler(CommandHandler("menu", show_welcome))
        app.add_handler(CommandHandler("help", show_help))
        
        # Обработчик сообщений
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

        logger.info("Бот запущен...")
        
        # Бесконечный цикл с перезапуском при ошибках
        while True:
            try:
                app.run_polling(
                    drop_pending_updates=True,
                    allowed_updates=['message'],
                    timeout=60
                )
            except Exception as e:
                logger.error(f"Бот упал: {e}")
                logger.info("Перезапуск через 10 секунд...")
                asyncio.run(asyncio.sleep(10))
                
    except Exception as e:
        logger.critical(f"Критическая ошибка при запуске бота: {e}")