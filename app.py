
import streamlit as st
import pandas as pd
import smtplib
import os
import io
import time
import ssl
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.message import EmailMessage
from email.utils import formataddr
from dotenv import load_dotenv


# 1. PAGE CONFIGURATION

st.set_page_config(
    page_title="Personalized Email Campaign",
    page_icon="📧",
    layout="wide"
)

st.title("Personalized Email Campaign")


# 2. LOAD BREVO CREDENTIALS

load_dotenv()

SMTP_HOST = os.getenv("SMTP_SERVER", "smtp-relay.brevo.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))

SMTP_USERNAME = os.getenv("SMTP_USERNAME")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")

SENDER_EMAIL = os.getenv("SENDER_EMAIL")
SENDER_NAME = os.getenv(
    "SENDER_NAME",
    "Email Campaign System"
)

MAX_WORKERS = 8


# 3. EMAIL TEMPLATE

SUBJECT = "Welcome to Ziza's First Coding Round!"


def create_email(name, recipient_email):

    message = EmailMessage()

    message["Subject"] = SUBJECT

    message["From"] = formataddr(
        (SENDER_NAME, SENDER_EMAIL)
    )

    message["To"] = recipient_email

    body = f"""Dear {name},

Welcome to Ziza's First Coding Round!

We are excited to have you participate. Best of luck!

Regards,
Team Ziza
"""

    message.set_content(body)

    return message


# 4. PARALLEL EMAIL SENDING FUNCTION

def send_email_batch(records):

    results = []

    def add_failed(name, recipient, error):

        results.append({
            "Name": name,
            "Email ID": recipient,
            "Status": "Failed",
            "Error": str(error)
        })

    try:

        # Connect to Brevo SMTP server

        with smtplib.SMTP(
            SMTP_HOST,
            SMTP_PORT,
            timeout=30
        ) as server:

            server.ehlo()

            server.starttls(
                context=ssl.create_default_context()
            )

            server.ehlo()

            # Authenticate using Brevo credentials

            server.login(
                SMTP_USERNAME,
                SMTP_PASSWORD
            )

            for index, (name, recipient) in enumerate(records):

                try:

                    email = create_email(
                        name,
                        recipient
                    )

                    refused = server.send_message(email)

                    if refused:

                        error = refused.get(
                            recipient,
                            "Recipient rejected by mail server"
                        )

                        add_failed(
                            name,
                            recipient,
                            error
                        )

                    else:

                        results.append({
                            "Name": name,
                            "Email ID": recipient,
                            "Status": "Sent",
                            "Error": ""
                        })

                except Exception as e:

                    add_failed(
                        name,
                        recipient,
                        str(e)
                    )

                    # Stop this worker if the SMTP connection
                    # is lost. Do not attempt remaining emails.

                    if (
                        isinstance(
                            e,
                            (
                                smtplib.SMTPServerDisconnected,
                                ConnectionError,
                                TimeoutError,
                                OSError
                            )
                        )
                        or server.sock is None
                    ):

                        for remaining_name, remaining_email in records[index + 1:]:

                            add_failed(
                                remaining_name,
                                remaining_email,
                                "Not attempted: SMTP connection lost."
                            )

                        break

    except Exception as e:

        # Handle SMTP connection and authentication failures

        processed_emails = {
            result["Email ID"]
            for result in results
        }

        for name, recipient in records:

            if recipient not in processed_emails:

                add_failed(
                    name,
                    recipient,
                    f"SMTP connection/login error: {e}"
                )

    return results


# 5. CSV FILE UPLOAD

st.header("Upload CSV File")

uploaded_file = st.file_uploader(
    "Choose a CSV file",
    type=["csv"]
)


if uploaded_file is not None:

    try:

        file_data = uploaded_file.getvalue()

        encodings = [
            "utf-8-sig",
            "utf-8",
            "utf-16",
            "cp1252",
            "latin1"
        ]

        df = None

        for encoding in encodings:

            try:

                df = pd.read_csv(
                    io.BytesIO(file_data),
                    encoding=encoding,
                    sep=None,
                    engine="python"
                )

                break

            except UnicodeDecodeError:
                continue

        if df is None:

            st.error("Unable to read the CSV file.")
            st.stop()

        # Remove extra spaces from column names

        df.columns = (
            df.columns.astype(str).str.strip()
        )


        # 6. CHECK CSV FORMAT

        if (
            len(df.columns) != 2
            or set(df.columns) != {"Name", "Email ID"}
        ):

            st.error(
                "Invalid CSV format! "
                "The file must contain exactly two columns: "
                "Name and Email ID."
            )

            st.stop()

        df = df[["Name", "Email ID"]].copy()


        # 7. DISPLAY RECIPIENT DETAILS

        st.success("CSV file uploaded successfully!")

        st.header("Recipient Details")

        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True
        )

        st.write(f"Total records: {len(df)}")


        # 8. VALIDATE RECIPIENT DETAILS

        # Clean recipient names

        df["Name"] = (
            df["Name"]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        # Remove leading/trailing spaces
        # Convert email addresses to lowercase

        df["Email ID"] = (
            df["Email ID"]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.lower()
        )

        # Validate email format

        email_pattern = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

        valid_email = df["Email ID"].str.match(
            email_pattern,
            na=False
        )

        # Validate names

        valid_name = df["Name"] != ""

        # Keep records with valid names and email addresses

        valid_mask = valid_name & valid_email

        valid_df = df[valid_mask].copy()

        # Remove duplicate email addresses
        # Keep only the first occurrence

        valid_df = valid_df.drop_duplicates(
            subset=["Email ID"],
            keep="first"
        )

        valid_df = valid_df.reset_index(drop=True)

        # Calculate skipped records


        st.write(
            f"Valid unique recipients: {len(valid_df)}"
        )


        # 9. SEND EMAILS

        st.header("Send Emails")

        if not valid_df.empty:

            if st.button(
                "Send Emails to All Recipients",
                type="primary",
                use_container_width=True
            ):

                if not all([
                    SMTP_USERNAME,
                    SMTP_PASSWORD,
                    SENDER_EMAIL
                ]):

                    st.error(
                        "Brevo credentials are missing. "
                        "Please check your .env file."
                    )

                else:

                    start_time = time.perf_counter()

                    status_text = st.empty()
                    progress_bar = st.progress(0)

                    all_results = []

                    # Convert DataFrame into recipient records

                    recipients = list(
                        valid_df[
                            ["Name", "Email ID"]
                        ].itertuples(index=False, name=None)
                    )

                    total = len(recipients)

                    # Divide recipients into batches

                    batch_size = (
                        total + MAX_WORKERS - 1
                    ) // MAX_WORKERS

                    batches = [
                        recipients[i:i + batch_size]
                        for i in range(0, total, batch_size)
                    ]

                    try:

                        with ThreadPoolExecutor(
                            max_workers=MAX_WORKERS
                        ) as executor:

                            futures = [
                                executor.submit(
                                    send_email_batch,
                                    batch
                                )
                                for batch in batches
                            ]

                            completed = 0

                            for future in as_completed(futures):

                                batch_results = future.result()

                                all_results.extend(batch_results)

                                completed += len(batch_results)

                                progress_bar.progress(
                                    min(completed / total, 1.0)
                                )


                        # 10. CALCULATE FINAL RESULTS

                        total_time = (
                            time.perf_counter() - start_time
                        )

                        results_df = pd.DataFrame(all_results)

                        # Preserve original CSV order

                        order = {
                            email: index
                            for index, (_, email) in enumerate(recipients)
                        }

                        results_df["_order"] = (
                            results_df["Email ID"].map(order)
                        )

                        results_df = (
                            results_df
                            .sort_values("_order")
                            .drop(columns="_order")
                            .reset_index(drop=True)
                        )

                        sent_count = (
                            results_df["Status"] == "Sent"
                        ).sum()

                        failed_count = (
                            results_df["Status"] == "Failed"
                        ).sum()

                        status_text.empty()


                        # 11. SENDING REPORT

                        st.header("Sending Details")

                        if failed_count == 0:

                            st.success(
                                "Email campaign completed!"
                            )

                        else:

                            st.warning(
                                "Email campaign completed with "
                                "some failed emails."
                            )

                        col1, col2, col3 = st.columns(3)

                        col1.metric(
                            "Successfully Sent",
                            int(sent_count)
                        )

                        col2.metric(
                            "Failed",
                            int(failed_count)
                        )

                        col3.metric(
                            "Total Sending Time",
                            f"{total_time:.2f} sec"
                        )


                        # 12. DISPLAY RECIPIENT-WISE RESULTS

                        st.dataframe(
                            results_df,
                            use_container_width=True,
                            hide_index=True
                        )

                        if failed_count > 0:

                            with st.expander(
                                "View email failure details"
                            ):

                                st.dataframe(
                                    results_df[
                                        results_df["Status"] == "Failed"
                                    ],
                                    use_container_width=True,
                                    hide_index=True
                                )


                        # 13. DOWNLOAD REPORT

                        csv_report = results_df.to_csv(
                            index=False
                        ).encode("utf-8")

                        st.download_button(
                            "Download Sending Report",
                            data=csv_report,
                            file_name="sending_report.csv",
                            mime="text/csv"
                        )


                    except Exception as e:

                        status_text.empty()

                        st.error(
                            f"An error occurred during sending: {e}"
                        )


    except pd.errors.EmptyDataError:

        st.error("The uploaded CSV file is empty.")

    except pd.errors.ParserError:

        st.error(
            "Unable to read the CSV file. Check its format."
        )

    except Exception as e:

        st.error(f"An error occurred: {e}")


else:

    st.info(
        "Please upload a CSV file to get started."
    )
