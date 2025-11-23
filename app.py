import os
import base64
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
import io

# Google API imports
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# Vertex AI imports
import vertexai
from vertexai.generative_models import GenerativeModel

# PDF processing imports
import PyPDF2
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor

# ========== CONFIGURATION ==========
PROJECT_ID = "axial-camp-477616-s7"  # ← YOUR PROJECT ID
LOCATION = "us-central1"
CHECK_INTERVAL = 60  # Check every 60 seconds
SEARCH_KEYWORD = "invoice"  # Email keyword to search for

# ========== GMAIL CREDENTIALS ==========
CLIENT_ID = 
CLIENT_SECRET = 
# ========================================

SCOPES = ['https://www.googleapis.com/auth/gmail.modify']

# Initialize Vertex AI
vertexai.init(project=PROJECT_ID, location=LOCATION)

SYSTEM_PROMPT = """
You are an advanced retinal specialist reviewing a new patient's ophthalmic medical records.
Your task is to generate a concise, professional, one-page medical summary based on the provided records.

Objectives:

Summarize the patient's ophthalmic history and findings into a clear, structured medical document (maximum one page).

On the first line, state:

The key reason for referral to a retina specialist.

Whether there is any use of drugs with known ophthalmic side effects, specifically hydroxychloroquine, pentosan polysulfate, or other relevant agents. If none are present, omit this part.

Include only information relevant to the referral reason and retinal findings.

Minimize general history and chief complaint unless they directly relate to the retinal issue.

Include only pertinent negatives.

Formatting Instructions:

Present the output as a professional medical report (no markdown or bullet formatting).

Use clear section headers followed by colon (e.g., "Patient:", "Reason for Referral:", "Findings:", "Assessment:", "Plan:").

Avoid unnecessary details, abbreviations, or formatting characters.

Ensure the OCR data (if applicable) is interpreted accurately and summarized crisply.

Final Line:
Always conclude the report with this sentence exactly:

"This is an AI generated summary, please review full records that is attached."
"""


def authenticate_gmail():
    """Authenticate with Gmail API - MANUAL CODE INPUT METHOD"""
    creds = None
    
    # Token file stores user's access and refresh tokens
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    
    # If no valid credentials, let user log in
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                # Save refreshed credentials
                with open('token.json', 'w') as token:
                    token.write(creds.to_json())
                return build('gmail', 'v1', credentials=creds)
            except Exception as e:
                print(f"⚠️  Token refresh failed: {e}")
                print("  Requesting new authentication...")
                creds = None
        
        if not creds:
            # Create flow with CLIENT_ID and CLIENT_SECRET
            flow = Flow.from_client_config(
                {
                    "installed": {
                        "client_id": CLIENT_ID,
                        "client_secret": CLIENT_SECRET,
                        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                        "token_uri": "https://oauth2.googleapis.com/token",
                        "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
                        "redirect_uris": ["urn:ietf:wg:oauth:2.0:oob"]
                    }
                },
                scopes=SCOPES,
                redirect_uri='urn:ietf:wg:oauth:2.0:oob'
            )
            
            # Get authorization URL
            auth_url, _ = flow.authorization_url(prompt='consent', access_type='offline', include_granted_scopes='true')
            
            print("\n" + "="*70)
            print("🔐 GMAIL AUTHENTICATION REQUIRED")
            print("="*70)
            print("\n📋 STEP 1: Copy this ENTIRE URL and paste it in your browser:")
            print(f"\n{auth_url}\n")
            print("📋 STEP 2: Login to your Gmail account")
            print("📋 STEP 3: Click 'Allow' to grant permissions")
            print("📋 STEP 4: Copy the code that appears (looks like: 4/0AeaY...)")
            print("="*70 + "\n")
            
            code = input("📥 Paste the authorization code here and press Enter: ").strip()
            
            try:
                # Exchange code for credentials
                flow.fetch_token(code=code)
                creds = flow.credentials
                print("\n✅ Authentication successful! Token saved.\n")
            except Exception as e:
                print(f"\n❌ Failed to authenticate: {e}")
                print("Please try again and make sure you copied the code correctly.\n")
                raise
        
        # Save credentials for next run
        with open('token.json', 'w') as token:
            token.write(creds.to_json())
    
    return build('gmail', 'v1', credentials=creds)


def get_unread_emails_with_keyword(service, keyword=SEARCH_KEYWORD):
    """Search for unread emails containing keyword in subject OR body"""
    try:
        query = f'{keyword} is:unread'
        results = service.users().messages().list(
            userId='me',
            q=query,
            maxResults=10
        ).execute()
        
        messages = results.get('messages', [])
        
        if messages:
            print(f"Found {len(messages)} unread email(s) containing '{keyword}'")
        
        return messages
    
    except HttpError as error:
        print(f"Error searching emails: {error}")
        return []


def extract_text_from_pdf(pdf_bytes):
    """Extract text from PDF bytes"""
    try:
        pdf_file = io.BytesIO(pdf_bytes)
        pdf_reader = PyPDF2.PdfReader(pdf_file)
        text = ""
        for page in pdf_reader.pages:
            text += page.extract_text() + "\n"
        return text
    except Exception as e:
        print(f"Error extracting text: {str(e)}")
        return None


def summarize_with_vertex(medical_text):
    """Generate summary using Vertex AI"""
    try:
        model = GenerativeModel("gemini-2.5-pro")
        full_prompt = f"{SYSTEM_PROMPT}\n\nHere are the medical records to summarize:\n\n{medical_text}"
        
        response = model.generate_content(
            full_prompt,
            generation_config={
                "temperature": 0.2,
                "max_output_tokens": 2048,
            }
        )
        
        summary = response.text.replace("**", "").replace("* ", "")
        return summary
    except Exception as e:
        print(f"Error generating summary: {str(e)}")
        return None


def create_summary_page(summary_text):
    """Create a full PDF page with the summary - WITH PROPER FORMATTING"""
    packet = io.BytesIO()
    can = canvas.Canvas(packet, pagesize=letter)
    
    # Page dimensions
    page_width, page_height = letter
    
    # Header with blue background
    can.setFillColor(HexColor('#1f77b4'))
    can.rect(0, page_height - 80, page_width, 80, fill=1, stroke=0)
    
    # Title in white
    can.setFillColor(HexColor('#FFFFFF'))
    can.setFont("Helvetica-Bold", 18)
    can.drawString(50, page_height - 45, "AI-GENERATED MEDICAL SUMMARY")
    
    # Timestamp
    can.setFont("Helvetica", 10)
    can.drawString(50, page_height - 65, f"Generated: {datetime.now().strftime('%B %d, %Y at %I:%M %p')}")
    
    # Summary content area
    can.setFillColor(HexColor('#000000'))
    
    # Split summary by common section headers and add proper spacing
    lines = []
    y_position = page_height - 110
    line_height = 14
    max_width = page_width - 100  # 50px margin on each side
    
    # Headers to detect and make bold
    section_headers = [
        "Reason for Referral:",
        "Patient:",
        "Findings:",
        "Past Medical History:",
        "Visual Acuity:",
        "Intraocular Pressure:",
        "Anterior Segment:",
        "Dilated Fundus Examination:",
        "OCT Macula:",
        "Assessment:",
        "Plan:",
        "This is an AI generated summary"
    ]
    
    # Split text into sentences and reconstruct with proper formatting
    sentences = summary_text.replace('. ', '.\n').split('\n')
    
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
            
        # Check if this is a section header
        is_header = False
        for header in section_headers:
            if sentence.startswith(header):
                is_header = True
                # Add extra space before headers (except first one)
                if lines:
                    y_position -= 8
                break
        
        # Word wrap the sentence
        words = sentence.split()
        current_line = ""
        
        font_name = "Helvetica-Bold" if is_header else "Helvetica"
        font_size = 11 if is_header else 10
        
        for word in words:
            test_line = current_line + " " + word if current_line else word
            if can.stringWidth(test_line, font_name, font_size) < max_width:
                current_line = test_line
            else:
                if current_line:
                    lines.append((current_line, font_name, font_size))
                current_line = word
        
        if current_line:
            lines.append((current_line, font_name, font_size))
    
    # Draw all lines
    for line, font_name, font_size in lines:
        if y_position < 100:  # Leave space at bottom
            can.setFont("Helvetica-Oblique", 9)
            can.setFillColor(HexColor('#999999'))
            can.drawString(50, 80, "... (Summary continues on next page - see full records)")
            break
        
        can.setFont(font_name, font_size)
        can.setFillColor(HexColor('#000000'))
        can.drawString(50, y_position, line)
        y_position -= line_height
    
    # Footer with warning
    can.setFont("Helvetica-Oblique", 9)
    can.setFillColor(HexColor('#666666'))
    can.drawString(50, 50, "⚠️  This is an AI-generated summary. Please review the complete medical records on the following pages.")
    
    # Page number
    can.setFont("Helvetica", 9)
    can.drawRightString(page_width - 50, 50, "Page 1 (Summary)")
    
    can.save()
    packet.seek(0)
    return packet


def prepend_summary_to_pdf(original_pdf_bytes, summary_text):
    """Create summary page and prepend it to the original PDF - NEW VERSION"""
    try:
        # Create the summary page
        summary_packet = create_summary_page(summary_text)
        summary_pdf = PyPDF2.PdfReader(summary_packet)
        summary_page = summary_pdf.pages[0]
        
        # Read the original PDF
        original_pdf = io.BytesIO(original_pdf_bytes)
        original_reader = PyPDF2.PdfReader(original_pdf)
        
        # Create new PDF writer
        pdf_writer = PyPDF2.PdfWriter()
        
        # Add summary page FIRST
        pdf_writer.add_page(summary_page)
        
        # Then add all original pages
        for page_num in range(len(original_reader.pages)):
            pdf_writer.add_page(original_reader.pages[page_num])
        
        # Write to bytes
        output = io.BytesIO()
        pdf_writer.write(output)
        output.seek(0)
        
        return output.getvalue()
    
    except Exception as e:
        print(f"Error prepending summary to PDF: {str(e)}")
        return None


def get_pdf_attachments(service, message_id):
    """Download PDF attachments from email"""
    try:
        message = service.users().messages().get(
            userId='me', id=message_id, format='full').execute()
        
        attachments = []
        
        if 'parts' in message['payload']:
            for part in message['payload']['parts']:
                if part['filename'] and part['filename'].lower().endswith('.pdf'):
                    if 'data' in part['body']:
                        data = part['body']['data']
                    else:
                        att_id = part['body']['attachmentId']
                        att = service.users().messages().attachments().get(
                            userId='me', messageId=message_id, id=att_id).execute()
                        data = att['data']
                    
                    file_data = base64.urlsafe_b64decode(data)
                    attachments.append({
                        'filename': part['filename'],
                        'data': file_data
                    })
        
        return attachments
    
    except Exception as e:
        print(f"Error getting attachments: {str(e)}")
        return []


def send_email_with_attachment(service, to_email, subject, body, attachment_data, filename):
    """Send email with processed PDF attachment - AUTO-REPLY FUNCTION"""
    try:
        message = MIMEMultipart()
        message['to'] = to_email
        message['subject'] = subject
        
        msg_body = MIMEText(body)
        message.attach(msg_body)
        
        # Attach PDF
        from email.mime.application import MIMEApplication
        pdf_part = MIMEApplication(attachment_data, _subtype='pdf')
        pdf_part.add_header('Content-Disposition', 'attachment', filename=filename)
        message.attach(pdf_part)
        
        raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode()
        send_message = service.users().messages().send(
            userId='me', body={'raw': raw_message}).execute()
        
        print(f"  ✅ Email sent! Message ID: {send_message['id']}")
        return True
    
    except Exception as e:
        print(f"  ❌ Error sending email: {str(e)}")
        return False


def process_invoice_email(service, message):
    """Process a single invoice email"""
    try:
        message_id = message['id']
        msg = service.users().messages().get(userId='me', id=message_id).execute()
        
        headers = msg['payload']['headers']
        sender = next((h['value'] for h in headers if h['name'] == 'From'), 'Unknown')
        subject = next((h['value'] for h in headers if h['name'] == 'Subject'), 'No Subject')
        snippet = msg.get('snippet', '')[:100]
        
        print(f"\n{'='*60}")
        print(f"Processing email from: {sender}")
        print(f"Subject: {subject}")
        print(f"Preview: {snippet}...")
        print(f"{'='*60}")
        
        attachments = get_pdf_attachments(service, message_id)
        
        if not attachments:
            print("⚠️  No PDF attachments found")
            return False
        
        print(f"📎 Found {len(attachments)} PDF attachment(s)")
        
        for attachment in attachments:
            print(f"\n📄 Processing: {attachment['filename']}")
            
            print("  ↳ Extracting text from PDF...")
            medical_text = extract_text_from_pdf(attachment['data'])
            
            if not medical_text:
                print("  ✗ Failed to extract text")
                continue
            
            print(f"  ✓ Extracted {len(medical_text)} characters")
            
            # ========== SAVE ORIGINAL PDF ==========
            print("  ↳ Saving original PDF...")
            original_filename = f"original_{attachment['filename']}"
            original_path = os.path.join('processed_invoices', 'originals', original_filename)
            os.makedirs(os.path.join('processed_invoices', 'originals'), exist_ok=True)
            
            with open(original_path, 'wb') as f:
                f.write(attachment['data'])
            
            print(f"  ✓ Original PDF saved: {original_path}")
            # =======================================
            
            print("  ↳ Generating AI summary...")
            summary = summarize_with_vertex(medical_text)
            
            if not summary:
                print("  ✗ Failed to generate summary")
                continue
            
            print(f"  ✓ Summary generated ({len(summary)} characters)")
            
            # ========== CREATE AND SAVE SUMMARY SEPARATELY ==========
            print("  ↳ Creating standalone summary PDF...")
            summary_packet = create_summary_page(summary)
            
            # Save summary as its own PDF file
            summary_filename = f"summary_{attachment['filename']}"
            summary_path = os.path.join('processed_invoices', 'summaries', summary_filename)
            os.makedirs(os.path.join('processed_invoices', 'summaries'), exist_ok=True)
            
            with open(summary_path, 'wb') as f:
                summary_pdf_reader = PyPDF2.PdfReader(summary_packet)
                summary_pdf_writer = PyPDF2.PdfWriter()
                summary_pdf_writer.add_page(summary_pdf_reader.pages[0])
                summary_pdf_writer.write(f)
            
            print(f"  ✓ Summary PDF saved: {summary_path}")
            # ========================================================
            
            print("  ↳ Creating summary page and prepending to PDF...")
            processed_pdf = prepend_summary_to_pdf(attachment['data'], summary)
            
            if not processed_pdf:
                print("  ✗ Failed to prepend summary")
                continue
            
            print("  ✓ Summary page prepended to PDF")
            
            output_filename = f"processed_{attachment['filename']}"
            output_path = os.path.join('processed_invoices', output_filename)
            
            os.makedirs('processed_invoices', exist_ok=True)
            
            with open(output_path, 'wb') as f:
                f.write(processed_pdf)
            
            print(f"  ✓ Saved: {output_path}")
            
            # ========== AUTO-REPLY ENABLED ==========
            print("  ↳ Sending processed PDF back to sender...")
            send_email_with_attachment(
                service,
                sender,
                f"Re: {subject} - AI Summary Added",
                "Hello,\n\nPlease find attached the medical record with AI-generated summary page prepended at the beginning.\n\nThe summary is on page 1, followed by the complete original medical records.\n\nThis is an automated response.\n\nBest regards,\nMedical Records Team",
                processed_pdf,
                output_filename
            )
            print("  ✓ Email sent to sender")
            # ========================================
        
        service.users().messages().modify(
            userId='me',
            id=message_id,
            body={'removeLabelIds': ['UNREAD']}
        ).execute()
        
        print(f"\n✅ Successfully processed email from {sender}!")
        return True
    
    except Exception as e:
        print(f"\n❌ Error processing email: {str(e)}")
        return False


def monitor_emails():
    """Main email monitoring loop"""
    print("╔════════════════════════════════════════════════════════════╗")
    print("║     Medical Records Email Processor - Starting...         ║")
    print("║     AUTO-REPLY: ENABLED ✅ | SUMMARY: PREPENDED 📄         ║")
    print("╚════════════════════════════════════════════════════════════╝")
    print(f"\n⚙️  Configuration:")
    print(f"   • Project: {PROJECT_ID}")
    print(f"   • Search keyword: '{SEARCH_KEYWORD}'")
    print(f"   • Check interval: {CHECK_INTERVAL} seconds")
    print(f"   • Output folders:")
    print(f"      - ./processed_invoices/ (combined PDFs)")
    print(f"      - ./processed_invoices/summaries/ (summary-only PDFs)")
    print(f"      - ./processed_invoices/originals/ (original PDFs)")
    print(f"   • Auto-reply: ENABLED (sends processed PDF back to sender)")
    print(f"   • Summary format: Full page prepended to start of document")
    print(f"\n🔄 Press Ctrl+C to stop\n")
    
    try:
        service = authenticate_gmail()
        print("✅ Gmail authenticated successfully\n")
    except Exception as e:
        print(f"❌ Authentication failed: {str(e)}")
        return
    
    processed_messages = set()
    check_count = 0
    
    try:
        while True:
            try:
                check_count += 1
                current_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                
                messages = get_unread_emails_with_keyword(service, SEARCH_KEYWORD)
                
                if messages:
                    print(f"\n[{current_time}] 📧 Found {len(messages)} new email(s)")
                    
                    for message in messages:
                        message_id = message['id']
                        
                        if message_id in processed_messages:
                            continue
                        
                        if process_invoice_email(service, message):
                            processed_messages.add(message_id)
                
                else:
                    if check_count % 10 == 0:
                        print(f"[{current_time}] 💤 No new emails (checked {check_count} times)")
                
                time.sleep(CHECK_INTERVAL)
            
            except HttpError as error:
                print(f"\n⚠️  Gmail API error: {error}")
                print(f"   Retrying in {CHECK_INTERVAL} seconds...")
                time.sleep(CHECK_INTERVAL)
            
            except Exception as e:
                print(f"\n⚠️  Unexpected error: {str(e)}")
                print(f"   Retrying in {CHECK_INTERVAL} seconds...")
                time.sleep(CHECK_INTERVAL)
    
    except KeyboardInterrupt:
        print("\n\n╔════════════════════════════════════════════════════════════╗")
        print("║     Email monitoring stopped by user                      ║")
        print("╚════════════════════════════════════════════════════════════╝")
        print(f"\n📊 Session Summary:")
        print(f"   • Total emails processed: {len(processed_messages)}")
        print(f"   • Total checks performed: {check_count}")
        print(f"   • Output folders:")
        print(f"      - ./processed_invoices/ (combined PDFs)")
        print(f"      - ./processed_invoices/summaries/ (summary-only PDFs)")
        print(f"      - ./processed_invoices/originals/ (original PDFs)")
        print(f"\n👋 Goodbye!\n")


if __name__ == "__main__":
    monitor_emails()