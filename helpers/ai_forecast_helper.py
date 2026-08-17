from helpers.config import base_forecast_logger as ai_forecast_logger
from django.conf import settings
import environ
from openai import OpenAI
from apps.common_dashboard_agent.utility.openai_key_loader import _build_email_html
import httpx
import requests
import pymysql
import urllib3
from datetime import datetime

env = environ.Env()
environ.Env.read_env()

OPENAI_CLIENT_ID = None
OPENAI_PROJECT_ID = None
OPENAI_KEY_TRACKING_ID = None
MAIL_SENT = False


def convert_forecast_month_to_date(month_str):
    """
    Converts 'Feb-26' → '2026-02-01'
    """
    try:
        dt = datetime.strptime(month_str, "%b-%y")
        return dt.strftime("%Y-%m-01")
    except Exception:
        return None


def load_openai_key_from_db(client_id=None):
    """
    Fetch active OpenAI API key from OpenAI config DB.
    Environment-wise DB credentials are loaded from .env
    """

    connection = None
    row = None

    try:
        mode = settings.MODE

        if mode == "DEV1":
            db_name = env("MYSQL_DATABASE_NAME")
            db_user = env("MYSQL_DATABASE_USER")
            db_password = env("MYSQL_DATABASE_PASSWORD")
            db_host = env("MYSQL_DATABASE_HOST")
            db_port = int(env("MYSQL_DATABASE_PORT"))
        elif mode in ["DEV", "TESTING", "PRODUCTION"]:
            db_name = env("AMPRO_DATABASE_NAME")
            db_user = env("AMPRO_DATABASE_USER")
            db_password = env("AMPRO_DATABASE_PASSWORD")
            db_host = env("AMPRO_DATABASE_HOST")
            db_port = int(env("AMPRO_DATABASE_PORT"))
        else:
            raise ValueError(f"Unsupported MODE: {mode}")

        connection = pymysql.connect(
            host=db_host,
            user=db_user,
            password=db_password,
            database=db_name,
            port=db_port,
            cursorclass=pymysql.cursors.Cursor,
            connect_timeout=20
        )

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    OpenAIKey,
                    ClientID,
                    ProjectIdOpenAI,
                    KeyTrackingIDOpenAI
                FROM clientopenaiKeys
                WHERE ClientID = %s
                AND IsActive = 1
                AND IntelligenceTypeId = %s
                AND KeyNameOpenAI = %s
                ORDER BY RowId DESC
                LIMIT 1
                """,
                [
                    1,
                    "100001",
                    "AI Forecast"
                ]
            )
            row = cursor.fetchone()

        if not row:
            raise ValueError("No active OpenAI record found")

        if not row[0]:
            ai_forecast_logger.error(
                "[OPENAI KEY EMPTY] client_id=%s project_id=%s tracking_id=%s",
                row[1],
                row[2],
                row[3]
            )
            return {
                "openai_key": "",
                "client_id": row[1],
                "project_id_openai": row[2],
                "key_tracking_id_openai": row[3]
            }

        return {
            "openai_key": row[0],
            "client_id": row[1],
            "project_id_openai": row[2],
            "key_tracking_id_openai": row[3]
        }

    except Exception:
        return None

    finally:
        try:
            if connection:
                connection.close()
        except Exception:
            pass


def get_openai_client(client_id=None):
    try:
        global OPENAI_CLIENT_ID
        global OPENAI_PROJECT_ID
        global OPENAI_KEY_TRACKING_ID

        key_data = load_openai_key_from_db(client_id)
        if key_data and key_data.get("openai_key"):
            ai_forecast_logger.info(
                "[OPENAI KEY] Loaded key ending with: ****%s",
                key_data["openai_key"][-4:]
            )
        else:
            ai_forecast_logger.warning("[OPENAI KEY] Key missing or empty")

        if not key_data:
            ai_forecast_logger.warning("[OPENAI] No API key available")
            return None

        OPENAI_CLIENT_ID = key_data["client_id"]
        OPENAI_PROJECT_ID = key_data["project_id_openai"]
        OPENAI_KEY_TRACKING_ID = key_data["key_tracking_id_openai"]

        openai_key = key_data["openai_key"]

        client = OpenAI(
            api_key=openai_key,
            timeout=httpx.Timeout(
                connect=10.0,
                read=900.0,
                write=30.0,
                pool=10.0,
            )
        )
        return client
    except Exception as e:
        ai_forecast_logger.exception(f"[OPENAI CLIENT ERROR] {e}")
        return None


def create_openai_response(
    client,
    final_prompt,
    MODEL_NAME,
    REASONING_LEVEL,
    operation_name="UNKNOWN",
    max_output_tokens=None,
):
    global MAIL_SENT

    try:
        if not client:
            ai_forecast_logger.error("[OPENAI] Client not initialized")
            if not MAIL_SENT:
                ai_forecast_logger.error(
                    "[MAIL META] client_id=%s project_id=%s tracking_id=%s",
                    OPENAI_CLIENT_ID,
                    OPENAI_PROJECT_ID,
                    OPENAI_KEY_TRACKING_ID
                )
                send_ai_failure_mail(
                    error_msg="Client initialization failed",
                    client_id=OPENAI_CLIENT_ID,
                    project_id_openai=OPENAI_PROJECT_ID,
                    key_tracking_id_openai=OPENAI_KEY_TRACKING_ID
                )
                MAIL_SENT = True
            return None

        create_kwargs = {
            "model": MODEL_NAME,
            "input": final_prompt,
            "text": {
                "format": {
                    "type": "text"
                },
                "verbosity": "medium"
            },
            "reasoning": {
                "effort": REASONING_LEVEL
            },
            "tools": [
                {
                    "type": "web_search",
                    "user_location": {
                        "type": "approximate"
                    },
                    "search_context_size": "medium"
                }
            ],
            "store": False,
            "include": [
                "reasoning.encrypted_content",
                "web_search_call.action.sources"
            ]
        }
        if max_output_tokens:
            create_kwargs["max_output_tokens"] = max_output_tokens

        response = client.responses.create(**create_kwargs)

        try:
            usage = getattr(response, "usage", None)
            input_tokens = getattr(usage, "input_tokens", 0) if usage else 0
            output_tokens = getattr(usage, "output_tokens", 0) if usage else 0
            total_tokens = getattr(usage, "total_tokens", 0) if usage else 0
            input_details = getattr(usage, "input_tokens_details", None) if usage else None
            output_details = getattr(usage, "output_tokens_details", None) if usage else None
            cached_input_tokens = (
                getattr(input_details, "cached_tokens", 0) if input_details else 0
            )
            reasoning_tokens = (
                getattr(output_details, "reasoning_tokens", 0) if output_details else 0
            )
            response_status = getattr(response, "status", "")
            incomplete = getattr(response, "incomplete_details", None)

            ai_forecast_logger.info(
                "\n"
                "================ OPENAI USAGE =================\n"
                "| %-24s | %-20s |\n"
                "|--------------------------|----------------------|\n"
                "| Operation                | %-20s |\n"
                "| Model                    | %-20s |\n"
                "| Status                   | %-20s |\n"
                "| Incomplete reason        | %-20s |\n"
                "| Input Tokens             | %-20s |\n"
                "| Output Tokens            | %-20s |\n"
                "| Total Tokens             | %-20s |\n"
                "| Reasoning Tokens         | %-20s |\n"
                "| Cached Input Tokens      | %-20s |\n"
                "| Context Characters       | %-20s |\n"
                "| Max output tokens        | %-20s |\n"
                "| Client ID                | %-20s |\n"
                "| Project ID               | %-20s |\n"
                "| Key Tracking ID          | %-20s |\n"
                "==================================================",
                "Field",
                "Value",
                operation_name,
                MODEL_NAME,
                response_status,
                getattr(incomplete, "reason", incomplete) if incomplete else "",
                input_tokens,
                output_tokens,
                total_tokens,
                reasoning_tokens,
                cached_input_tokens,
                len(final_prompt),
                max_output_tokens or "",
                OPENAI_CLIENT_ID,
                OPENAI_PROJECT_ID,
                OPENAI_KEY_TRACKING_ID
            )
        except Exception as usage_error:
            ai_forecast_logger.exception(
                "[OPENAI USAGE LOG ERROR] %s",
                usage_error
            )

        return response

    except Exception as e:
        ai_forecast_logger.exception(f"[OPENAI RESPONSE ERROR] {e}")
        if not MAIL_SENT:
            ai_forecast_logger.error(
                "[MAIL META] client_id=%s project_id=%s tracking_id=%s",
                OPENAI_CLIENT_ID,
                OPENAI_PROJECT_ID,
                OPENAI_KEY_TRACKING_ID
            )
            send_ai_failure_mail(
                error_msg=str(e),
                client_id=OPENAI_CLIENT_ID,
                project_id_openai=OPENAI_PROJECT_ID,
                key_tracking_id_openai=OPENAI_KEY_TRACKING_ID
            )
            MAIL_SENT = True
        return None


def send_ai_failure_mail(
    error_msg,
    client_id=None,
    project_id_openai=None,
    key_tracking_id_openai=None
):
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    try:
        url = env("MAIL_API_URL")
        mail_key = env("MAIL_API_KEY")
        headers = {
            "Mailkey": mail_key,
            "User-Agent": "PythonRequests/2.31.0",
        }
        subject = "Client OpenAPI key failure notification"

        try:
            body = _build_email_html(
                client_id=client_id or "N/A",
                client_name="AI Forecast",
                intelligence_type_id="AI Forecast",
                project_id_openai=project_id_openai or "N/A",
                key_tracking_id_openai=key_tracking_id_openai or "N/A",
                failure_reason="Issue related to OPENAI API key calling",
                request_id="N/A",
                environment=settings.MODE,
                fallback_status="Failed",
                timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            )
        except Exception as template_error:
            ai_forecast_logger.exception(
                f"[AI_MAIL_TEMPLATE_ERROR] {template_error}"
            )
            body = f"""
            <html>
                <body>
                    <h3>AI Forecast Failure</h3>
                    <p>{error_msg}</p>
                </body>
            </html>
            """

        payload = {
            "FromMail": "amplifipro@thesmartcube.com",
            "ToMail": "mayank.gupta@wns.com",
            "BCC": "",
            "Provider": "sendinblue",
            "Subject": subject,
            "MailMessage": body,
        }

        ai_forecast_logger.info("[AI_MAIL] Sending failure mail...")
        response = requests.post(
            url=url,
            headers=headers,
            data=payload,
            verify=False,
            timeout=30,
        )
        ai_forecast_logger.info(f"[AI_MAIL] Status: {response.status_code}")
        ai_forecast_logger.info(f"[AI_MAIL] Response: {response.text}")
        return response
    except Exception as e:
        ai_forecast_logger.exception(f"[AI_MAIL_FAILED] {str(e)}")
        return None
