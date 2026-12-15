
PROJECT OVERVIEW
EduAgent is a local-first AI classroom assistant built for educators. 
It combines Retrieval-Augmented Generation (RAG) for curriculum document Q&A, 
automated student risk analytics, lesson/quiz generation, and strict 
teacher-in-the-loop approval guardrails.


1. SOFTWARE, TOOLS & LIBRARIES (WITH VERSIONS)

System Software & Tools:
- Operating System: macOS, Windows, or Linux
- Python: Version 3.10 
- Database: SQLite 3 (Built into Python with FTS5 Full-Text Search support)
- Web Browser: Google Chrome or Safari

Core Python Libraries & Versions:
- fastapi==0.115.0             (Asynchronous backend web framework)
- uvicorn==0.30.6              (ASGI web server to run FastAPI)
- sqlalchemy==2.0.35           (Database ORM for SQLite management)
- pydantic==2.9.2              (Data validation and API schemas)
- python-dotenv==1.0.1         (Environment variable management)
- python-multipart==0.0.12     (Required for handling file & roster uploads)
- pypdf==5.0.1                 (PDF text extraction for curriculum uploads)
- openai==1.51.0               (LLM API client for AI completions)
- anthropic==0.34.2            (Optional LLM API client support)

Frontend Technologies (No installation required):
- HTML5, CSS, Vanilla JavaScript (Located in the /static directory)





2. INSTALLATION COMMANDS

Step 1: Open your terminal (Terminal on macOS/Linux, Command Prompt or PowerShell 
        on Windows) and navigate into the main EduAgent project folder:
        cd path/to/eduagent

Step 2: Create a virtual environment:
        python3 -m venv venv

Step 3: Activate the virtual environment:
        - On macOS/Linux:
          source venv/bin/activate
        - On Windows:
          venv\Scripts\activate

Step 4: Install all required Python libraries:
        pip install fastapi==0.115.0 uvicorn==0.30.6 sqlalchemy==2.0.35 pydantic==2.9.2 python-dotenv==1.0.1 python-multipart==0.0.12 pypdf==5.0.1 openai==1.51.0 anthropic==0.34.2

        (Alternatively,a requirements.txt file is present, run:
         pip install -r requirements.txt)




3. HOW TO START & RUN THE PROJECT

Entry Point File:
- main.py (Backend server entry point)
- static/index.html (Automatically served as the web interface)

Command to Start the Server:
Run the following command in your terminal inside the project directory:
uvicorn main:app --reload

How to Open the App:
1. Wait until the terminal displays: "Uvicorn running on http://127.0.0.1:8000"
2. Open your web browser and go to:
   http://127.0.0.1:8000

(Optional: To view interactive API documentation, visit http://127.0.0.1:8000/docs)






4. REQUIRED CONFIGURATION & SETUP

Before running the application, create a file named ".env" in the root directory 
(the exact same folder as main.py) and add the following configuration keys:

OPENAI_API_KEY=your_api_key_here
AI_PROVIDER=openai
OPENAI_MODEL=gpt-4o-mini
GRADE_AT_RISK_BELOW=70
ATTENDANCE_AT_RISK_BELOW=85

Note: 
- Replace "your_api_key_here" with your valid provider API key.
- Never commit or share your .env file publicly.
- The "uploads/" folder, "static/" folder, and SQLite database file will be 
  created automatically on first launch.







5. COMMON ERRORS & SIMPLE TROUBLESHOOTING

Error 1: "ModuleNotFoundError: No module named 'fastapi'" (or 'uvicorn', etc.)
- Cause: Your virtual environment is not activated or packages were not installed.
- Fix: Run "source venv/bin/activate" (Mac) or "venv\Scripts\activate" (Windows), 
       then re-run the pip install command from Section 2.

Error 2: "Live AI request failed" or "AIConfigError" in the chat/briefing
- Cause: The .env file is missing, misnamed, or contains an invalid API key.
- Fix: Ensure the file is named ".env" (not ".env.txt"), sits in the same folder 
       as main.py, and contains a valid API key. Restart the server after editing.

Error 3: "Form data requires 'python-multipart' to be installed"
- Cause: Missing upload dependency when uploading PDFs or CSV rosters.
- Fix: Run "pip install python-multipart==0.0.12" and restart the server.

Error 4: "Address already in use" (Port 8000 is busy)
- Cause: Another instance of the server is already running in the background.
- Fix: Stop the previous terminal process using Ctrl + C, or start the server 
       on a different port using: uvicorn main:app --reload --port 8001

Error 5: "No extractable text was found in that file" when uploading a PDF
- Cause: The uploaded PDF is a scanned image rather than selectable text.
- Fix: Upload a text-based PDF, Markdown (.md), TXT, or CSV file.
