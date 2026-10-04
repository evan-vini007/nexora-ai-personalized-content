import re


# ============================================================
# TEXT HELPERS
# ============================================================

def clean_text(text):
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


# ============================================================
# QUESTION TYPE DETECTION
# ============================================================

def contains_phrase(text, phrases):
    """
    Whole-word phrase matching, so "vs" does not match
    "canvas" and "cons" does not match "constructor".
    """

    return any(
        re.search(
            r"\b" + re.escape(phrase) + r"\b",
            text
        )
        for phrase in phrases
    )


def detect_question_type(question):
    q = question.lower().strip()

    if contains_phrase(q, [
        "write code",
        "give code",
        "program for",
        "code for",
        "implement",
        "syntax",
        "coding"
    ]):
        return "code"

    if contains_phrase(q, [
        "difference between",
        "differences between",
        "compare",
        "comparison",
        "differentiate",
        "vs",
        "versus",
        "distinguish"
    ]):
        return "comparison"

    if contains_phrase(q, [
        "what is",
        "define",
        "definition of",
        "meaning of",
        "what do you mean by"
    ]):
        return "definition"

    if contains_phrase(q, [
        "how does",
        "how do",
        "how can",
        "how to",
        "steps to",
        "process of"
    ]):
        return "how"

    if contains_phrase(q, [
        "why is",
        "why are",
        "why do",
        "why does",
        "why use",
        "importance of"
    ]):
        return "why"

    if contains_phrase(q, [
        "advantages",
        "benefits",
        "pros"
    ]):
        return "advantages"

    if contains_phrase(q, [
        "disadvantages",
        "limitations",
        "drawbacks",
        "cons"
    ]):
        return "disadvantages"

    if contains_phrase(q, [
        "example",
        "examples",
        "give an example",
        "real world example"
    ]):
        return "example"

    if contains_phrase(q, [
        "explain",
        "explanation",
        "describe"
    ]):
        return "explanation"

    return "general"


# ============================================================
# SUBJECT EXTRACTION
# ============================================================

def extract_subject(question):
    q = clean_text(question)

    patterns = [
        r"what\s+is\s+(?:a\s+|an\s+)?(.+?)(?:\?|$)",
        r"define\s+(.+?)(?:\?|$)",
        r"definition\s+of\s+(.+?)(?:\?|$)",
        r"meaning\s+of\s+(.+?)(?:\?|$)",
        r"explain\s+(.+?)(?:\?|$)",
        r"describe\s+(.+?)(?:\?|$)",
        r"how\s+does\s+(.+?)\s+work(?:\?|$)",
        r"how\s+do\s+(.+?)\s+work(?:\?|$)",
        r"why\s+is\s+(.+?)(?:\?|$)",
        r"advantages\s+of\s+(.+?)(?:\?|$)",
        r"benefits\s+of\s+(.+?)(?:\?|$)",
        r"disadvantages\s+of\s+(.+?)(?:\?|$)",
        r"limitations\s+of\s+(.+?)(?:\?|$)",
        r"example\s+of\s+(.+?)(?:\?|$)",
        r"code\s+for\s+(.+?)(?:\?|$)"
    ]

    for pattern in patterns:
        match = re.search(
            pattern,
            q,
            re.IGNORECASE
        )

        if match:
            subject = match.group(1).strip()

            subject = re.sub(
                r"\b(in|using|with)\s+"
                r"(java|python|javascript|c\+\+)\b",
                "",
                subject,
                flags=re.IGNORECASE
            )

            return clean_text(subject)

    return q


# ============================================================
# KNOWLEDGE BASE
# ============================================================

KNOWLEDGE = {

    "recursion": {
        "title": "Recursion in Java",

        "definition":
            "Recursion is a technique where a method calls itself to solve a problem by breaking it into smaller versions of the same problem.",

        "explanation":
            "A recursive method repeatedly calls itself until it reaches a base condition. The base condition stops the recursive calls.",

        "why":
            "Recursion is useful when a problem can naturally be divided into smaller similar problems, such as tree traversal, factorial calculation, and searching.",

        "advantages": [
            "Makes some complex problems easier to express.",
            "Works naturally with tree and hierarchical structures.",
            "Can reduce the amount of code needed for certain algorithms."
        ],

        "disadvantages": [
            "Uses additional memory because of the call stack.",
            "Incorrect base conditions can cause infinite recursion.",
            "Deep recursion may cause stack overflow."
        ],

        "example":
            "A factorial calculation is a common example. For example, 5! can be represented as 5 × 4 × 3 × 2 × 1.",

        "steps": [
            "Define the recursive method.",
            "Define the base condition.",
            "Make the method call itself with a smaller input.",
            "Continue until the base condition is reached."
        ],

        "code":
'''public class RecursionExample {

    static int factorial(int n) {

        if (n <= 1) {
            return 1;
        }

        return n * factorial(n - 1);
    }

    public static void main(String[] args) {

        System.out.println(factorial(5));
    }
}''',

        "visual":
            "factorial(5) → 5 × factorial(4) → 5 × 4 × factorial(3) → ... → 120",

        "walkthrough":
            "factorial(5) calls factorial(4), which calls factorial(3), then factorial(2), and finally factorial(1). The base condition returns 1, after which the results are combined.",

        "keywords": [
            "recursion",
            "recursive",
            "recursive function",
            "recursive method"
        ]
    },

    "inheritance": {
        "title": "Inheritance in Java",

        "definition":
            "Inheritance is an object-oriented programming mechanism where one class acquires properties and methods from another class.",

        "explanation":
            "The existing class is called the parent or superclass, while the class that inherits from it is called the child or subclass.",

        "why":
            "Inheritance supports code reuse and allows related classes to share common behavior.",

        "advantages": [
            "Promotes code reuse.",
            "Reduces duplicate code.",
            "Supports hierarchical class relationships.",
            "Can support method overriding."
        ],

        "disadvantages": [
            "Creates dependency between parent and child classes.",
            "Deep inheritance hierarchies can become difficult to maintain."
        ],

        "example":
            "If Vehicle contains a method called start(), a Car class can inherit Vehicle and use that method.",

        "steps": [
            "Create a parent class.",
            "Create a child class.",
            "Use the extends keyword.",
            "The child class can access inherited members according to their access modifiers."
        ],

        "code":
'''class Vehicle {

    void start() {
        System.out.println("Vehicle starts");
    }
}

class Car extends Vehicle {

    void drive() {
        System.out.println("Car drives");
    }
}

public class Main {

    public static void main(String[] args) {

        Car car = new Car();

        car.start();
        car.drive();
    }
}''',

        "visual":
            "Vehicle → Car",

        "walkthrough":
            "Car extends Vehicle, so a Car object can use the inherited start() method along with its own drive() method."
    },

    "encapsulation": {
        "title": "Encapsulation in Java",

        "definition":
            "Encapsulation is the process of combining data and methods inside a class while controlling direct access to the data.",

        "explanation":
            "In Java, encapsulation is commonly implemented using private variables and public getter and setter methods.",

        "why":
            "Encapsulation helps protect data and allows controlled access to an object's internal state.",

        "advantages": [
            "Protects data from direct modification.",
            "Provides controlled access.",
            "Improves maintainability.",
            "Makes code easier to manage."
        ],

        "disadvantages": [
            "Requires additional getter and setter methods.",
            "Can increase the amount of code."
        ],

        "example":
            "A BankAccount class can keep the balance private and provide methods to deposit or withdraw money.",

        "steps": [
            "Declare variables as private.",
            "Create public getter methods.",
            "Create public setter methods when modification is required.",
            "Use the methods to control access."
        ],

        "code":
'''class BankAccount {

    private double balance;

    public void setBalance(double balance) {

        if (balance >= 0) {
            this.balance = balance;
        }
    }

    public double getBalance() {
        return balance;
    }
}''',

        "visual":
            "Private Data → Getter/Setter → Controlled Access",

        "walkthrough":
            "The balance cannot be accessed directly from outside the class. The setter controls how the value is changed, while the getter provides access to the value."
    },

    "polymorphism": {
        "title": "Polymorphism in Java",

        "definition":
            "Polymorphism means one interface or reference can represent different forms of an object.",

        "explanation":
            "Java supports polymorphism mainly through method overloading and method overriding.",

        "why":
            "Polymorphism allows programs to work with different object types through a common interface or parent reference.",

        "advantages": [
            "Improves flexibility.",
            "Supports reusable designs.",
            "Reduces tightly coupled code.",
            "Makes object-oriented systems easier to extend."
        ],

        "disadvantages": [
            "Can make program behavior harder to understand.",
            "Method overriding may require careful design."
        ],

        "example":
            "A parent Animal reference can refer to Dog or Cat objects, and the appropriate overridden method can execute.",

        "steps": [
            "Create a parent class or interface.",
            "Create child classes.",
            "Override a common method.",
            "Use a parent reference to access different child objects."
        ],

        "code":
'''class Animal {

    void sound() {
        System.out.println("Animal sound");
    }
}

class Dog extends Animal {

    @Override
    void sound() {
        System.out.println("Dog barks");
    }
}

public class Main {

    public static void main(String[] args) {

        Animal animal = new Dog();

        animal.sound();
    }
}''',

        "visual":
            "Animal reference → Dog object → Dog.sound()",

        "walkthrough":
            "The reference type is Animal, but the actual object is Dog. Java therefore executes the overridden sound() method in Dog."
    },

    "abstraction": {
        "title": "Abstraction in Java",

        "definition":
            "Abstraction is the process of hiding implementation details and exposing only the essential functionality.",

        "explanation":
            "Java provides abstraction using abstract classes and interfaces.",

        "why":
            "Abstraction reduces unnecessary complexity and allows users to interact with an object through essential operations.",

        "advantages": [
            "Reduces implementation complexity.",
            "Improves maintainability.",
            "Provides a clear interface.",
            "Supports flexible designs."
        ],

        "disadvantages": [
            "Can increase design complexity.",
            "Requires careful identification of essential behavior."
        ],

        "example":
            "A user can call a car's start() operation without needing to know all the internal engine operations.",

        "steps": [
            "Identify essential operations.",
            "Hide unnecessary implementation details.",
            "Use an abstract class or interface.",
            "Implement the required behavior in subclasses."
        ],

        "code":
'''abstract class Vehicle {

    abstract void start();
}

class Car extends Vehicle {

    @Override
    void start() {
        System.out.println("Car starts");
    }
}''',

        "visual":
            "User → Simple Interface → Hidden Implementation",

        "walkthrough":
            "The abstract class defines what the vehicle should do. The Car class provides the actual implementation."
    },

    "machine learning": {
        "title": "Machine Learning",

        "definition":
            "Machine learning is a branch of artificial intelligence where systems learn patterns from data to make predictions or decisions.",

        "explanation":
            "Instead of explicitly programming every rule, a machine learning system learns patterns from examples.",

        "why":
            "Machine learning is useful when large amounts of data can help a system identify patterns or make predictions.",

        "advantages": [
            "Can identify patterns in large datasets.",
            "Can automate prediction tasks.",
            "Can improve performance as more suitable data becomes available."
        ],

        "disadvantages": [
            "Requires suitable training data.",
            "Poor-quality data can produce poor results.",
            "Training can require significant computational resources."
        ],

        "example":
            "A spam classifier can learn from previously labelled emails and classify new emails as spam or not spam.",

        "steps": [
            "Collect data.",
            "Clean and prepare the data.",
            "Train a model.",
            "Evaluate the model.",
            "Use the trained model for predictions."
        ],

        "code":
'''from sklearn.linear_model import LinearRegression

# Hours studied -> exam score
X_train = [[1], [2], [3], [4], [5]]
y_train = [52, 58, 65, 70, 77]

model = LinearRegression()

model.fit(X_train, y_train)

prediction = model.predict([[6]])

print(prediction)''',

        "visual":
            "Data → Training → Model → Prediction",

        "walkthrough":
            "The model receives training examples, learns patterns from them, and then uses the learned patterns to make predictions on new data."
    },

    "artificial intelligence": {
        "title": "Artificial Intelligence",

        "definition":
            "Artificial intelligence is a field of computing focused on creating systems that can perform tasks that normally require aspects of human intelligence.",

        "explanation":
            "AI systems can be designed for tasks such as reasoning, language processing, perception, planning, and decision-making.",

        "why":
            "AI can automate complex tasks and assist people in analyzing information and making decisions.",

        "advantages": [
            "Can automate repetitive tasks.",
            "Can process large amounts of information.",
            "Can support decision-making.",
            "Can operate consistently for suitable tasks."
        ],

        "disadvantages": [
            "Can require significant data and computing resources.",
            "AI systems can produce incorrect results.",
            "Poorly designed systems can inherit problems from their data or rules."
        ],

        "example":
            "A virtual assistant that understands natural-language questions and provides responses is an example of an AI application.",

        "steps": [
            "Collect relevant information.",
            "Process the input.",
            "Apply rules or learned patterns.",
            "Produce an output or decision."
        ],

        "code":
'''def simple_ai_response(question):

    if "hello" in question.lower():
        return "Hello!"

    return "I need more information."''',

        "visual":
            "Input → AI Processing → Output",

        "walkthrough":
            "The system receives an input, processes it using rules or learned patterns, and produces an output."
    },

    "object oriented programming": {
        "title": "Object-Oriented Programming",

        "definition":
            "Object-oriented programming is a programming paradigm that organizes software around objects containing data and behavior.",

        "explanation":
            "The major object-oriented concepts include encapsulation, inheritance, polymorphism, and abstraction.",

        "why":
            "OOP helps organize large programs into reusable and manageable components.",

        "advantages": [
            "Supports code reuse.",
            "Improves program organization.",
            "Encourages modular design.",
            "Supports abstraction and encapsulation."
        ],

        "disadvantages": [
            "Can introduce additional design complexity.",
            "May require more planning for small programs."
        ],

        "example":
            "A Student class can contain student data and methods such as displayDetails().",

        "steps": [
            "Identify objects.",
            "Define classes.",
            "Add attributes and methods.",
            "Use relationships such as inheritance when appropriate."
        ],

        "code":
'''class Student {

    String name;

    void display() {
        System.out.println(name);
    }
}''',

        "visual":
            "Class → Objects → Data + Methods",

        "walkthrough":
            "A class defines the structure and behavior. Objects are created from that class and contain actual values."
    },

    "cyber security": {
        "title": "Cyber Security",

        "definition":
            "Cyber security is the practice of protecting systems, networks, applications, and data from unauthorized access, attacks, and disruption.",

        "explanation":
            "Cyber security combines technologies, processes, and practices to reduce security risks.",

        "why":
            "Organizations use cyber security to protect sensitive information, services, and infrastructure.",

        "advantages": [
            "Protects sensitive information.",
            "Reduces security risks.",
            "Helps protect systems and networks.",
            "Supports safer digital operations."
        ],

        "disadvantages": [
            "Requires continuous monitoring.",
            "Security measures can require resources and maintenance.",
            "No security system can guarantee that every attack will be prevented."
        ],

        "example":
            "An intrusion detection system can monitor network traffic and identify suspicious activity.",

        "steps": [
            "Identify assets and risks.",
            "Apply security controls.",
            "Monitor systems.",
            "Detect suspicious activity.",
            "Respond to incidents."
        ],

        "code":
'''def check_login(username, password):

    if username == "admin" and password == "secure":
        return "Access granted"

    return "Access denied"''',

        "visual":
            "Protect → Detect → Respond → Recover",

        "walkthrough":
            "Security starts with protecting important resources, monitoring for suspicious activity, detecting incidents, responding to them, and recovering affected systems."
    }
}


def code_language(code):
    """Best-effort fence language for a knowledge-base code example."""

    if re.search(r"\b(class|void|System\.out)\b", code) and "{" in code:
        return "java"

    return "python"


# ============================================================
# ALIASES
# ============================================================

ALIASES = {
    "recursion in java": "recursion",
    "recursive function": "recursion",
    "recursive method": "recursion",

    "inheritance in java": "inheritance",
    "java inheritance": "inheritance",

    "encapsulation in java": "encapsulation",
    "java encapsulation": "encapsulation",

    "polymorphism in java": "polymorphism",
    "java polymorphism": "polymorphism",

    "abstraction in java": "abstraction",
    "java abstraction": "abstraction",

    "machine learning": "machine learning",
    "ml": "machine learning",
    "machine learning basics": "machine learning",

    "artificial intelligence": "artificial intelligence",
    "ai": "artificial intelligence",
    "artificial intelligence basics": "artificial intelligence",

    "oop": "object oriented programming",
    "oops": "object oriented programming",
    "object oriented programming": "object oriented programming",

    "cyber security": "cyber security",
    "cybersecurity": "cyber security",
    "cyber security basics": "cyber security"
}


# ============================================================
# SUBJECT NORMALIZATION
# ============================================================

def normalize_subject(subject):

    subject = clean_text(subject).lower()

    subject = re.sub(
        r"\b(in|using|with)\s+"
        r"(java|python|javascript|c\+\+)\b",
        "",
        subject
    )

    subject = subject.replace("?", "").strip()

    return subject


# ============================================================
# DIRECT TOPIC UNDERSTANDING
# ============================================================

def detect_topic_from_question(question):

    q = clean_text(question).lower()

    # More specific multi-word concepts first.
    topic_patterns = [
        ("object oriented programming", [
            r"\bobject[\s-]+oriented[\s-]+programming\b",
            r"\boop\b",
            r"\boops\b"
        ]),

        ("machine learning", [
            r"\bmachine[\s-]+learning\b",
            r"\bml\b"
        ]),

        ("artificial intelligence", [
            r"\bartificial[\s-]+intelligence\b",
            r"\bai\b"
        ]),

        ("cyber security", [
            r"\bcyber[\s-]+security\b",
            r"\bcybersecurity\b"
        ]),

        ("recursion", [
            r"\brecursion\b",
            r"\brecursive\b"
        ]),

        ("inheritance", [
            r"\binheritance\b",
            r"\binherit\b"
        ]),

        ("encapsulation", [
            r"\bencapsulation\b",
            r"\bencapsulate\b"
        ]),

        ("polymorphism", [
            r"\bpolymorphism\b",
            r"\bpolymorphic\b"
        ]),

        ("abstraction", [
            r"\babstraction\b",
            r"\babstract\b"
        ])
    ]

    for topic, patterns in topic_patterns:

        for pattern in patterns:

            if re.search(pattern, q):

                return topic

    return None


# ============================================================
# KNOWLEDGE LOOKUP
# ============================================================

def find_knowledge(subject):

    normalized = normalize_subject(subject)

    if normalized in ALIASES:
        return ALIASES[normalized]

    if normalized in KNOWLEDGE:
        return normalized

    # Exact keyword matching only.
    # This prevents unrelated topics from being selected
    # because of weak word overlap.

    for key, data in KNOWLEDGE.items():

        keywords = data.get("keywords", [])

        for keyword in keywords:

            if re.search(
                r"\b" + re.escape(keyword.lower()) + r"\b",
                normalized
            ):
                return key

    return None


# ============================================================
# COMPARISON EXTRACTION
# ============================================================

def extract_comparison_subjects(question):

    q = clean_text(question).lower()

    candidates = []

    # Directly detect concepts mentioned anywhere.
    for key in KNOWLEDGE:

        if key in q:
            candidates.append(key)

    # Remove duplicates.
    result = []

    for item in candidates:

        if item not in result:
            result.append(item)

    return result[:2]


# ============================================================
# PERSONALIZATION
# ============================================================

UNIVERSAL_INTERESTS = {
    "Education & Learning": "how people study, teach and learn",
    "Science & Technology": "experiments, inventions and the devices around you",
    "Business & Finance": "how companies plan, decide and manage money",
    "Health & Wellness": "the body, food, sleep and exercise",
    "Psychology": "how people think, remember and behave",
    "Arts & Creativity": "patterns, design, music and art",
    "History & Culture": "how ideas and traditions developed over time",
    "Nature & Environment": "plants, animals, weather and ecosystems",
    "Sports & Fitness": "training, matches and athletes' performance",
    "Current Affairs": "news and decisions that affect society today",
    "Travel & Exploration": "journeys, maps and new places",
    "Personal Development": "habits, goals and everyday skills",
}


def create_personalized_connection(interests, subject):

    interests_lower = [
        str(i).lower()
        for i in interests
    ]

    connections = []

    if any("java" in i for i in interests_lower):

        connections.append(
            f"Since you are interested in Java, {subject} can be connected to Java programming concepts."
        )

    if any(
        i == "ai" or
        "artificial intelligence" in i
        for i in interests_lower
    ):

        connections.append(
            "This topic can also be related to AI concepts when applicable."
        )

    if any(
        "machine learning" in i or
        i == "ml"
        for i in interests_lower
    ):

        connections.append(
            "You can connect this concept with machine learning workflows and data-driven applications."
        )

    if any("cyber" in i for i in interests_lower):

        connections.append(
            "This concept can also be useful when understanding cyber security systems and applications."
        )

    if any("python" in i for i in interests_lower):

        connections.append(
            "You can explore the same idea using Python implementations as well."
        )

    if any("web" in i for i in interests_lower):

        connections.append(
            "This concept can be applied to web application development."
        )

    if any("cloud" in i for i in interests_lower):

        connections.append(
            "This concept can also appear in cloud-based applications."
        )

    # The interests offered on the page: a pointer to where the reader
    # can look for the idea, never a claim about the topic.
    for name, where in UNIVERSAL_INTERESTS.items():
        if name.lower() in interests_lower:
            connections.append(
                f"With your interest in {name.lower()}, look for {subject} in {where}."
            )
            break

    if "general knowledge" in interests_lower and not connections:
        connections.append(
            f"Think of where {subject} shows up in everyday life."
        )

    if not connections:

        connections.append(
            f"Focus on understanding the core idea of {subject} first, then connect it to practical applications."
        )

    return " ".join(connections)


def level_note(level):

    level = str(level).lower()

    if level == "beginner":

        return (
            "Since you are at beginner level, focus first on "
            "the basic idea and a simple example."
        )

    if level == "advanced":

        return (
            "Since you are at an advanced level, pay attention "
            "to implementation details, trade-offs, and practical usage."
        )

    return (
        "At intermediate level, focus on both the concept "
        "and how it is applied in programs."
    )


def create_introduction(subject, style, level):

    style = str(style).lower()

    if style == "story-based":

        return (
            f"### Your Story\n\n"
            f"Imagine you are working on a problem where you need "
            f"to understand **{subject}**. "
            f"Let's learn it through a simple situation before "
            f"looking at the technical details."
        )

    if style == "practical":

        return (
            f"### Practical View\n\n"
            f"Let's understand **{subject}** through a practical "
            f"programming situation."
        )

    if style == "visual":

        return (
            f"### Visual Learning\n\n"
            f"We will understand **{subject}** using a simple "
            f"flow and example."
        )

    return (
        f"### Simple Explanation\n\n"
        f"Let's understand **{subject}** step by step."
    )


# ============================================================
# COMPARISON ANSWER
# ============================================================

def build_comparison_answer(
    first_key,
    second_key,
    interests,
    level
):

    first = KNOWLEDGE[first_key]
    second = KNOWLEDGE[second_key]

    answer = []

    answer.append(
        f"### {first['title']} vs {second['title']}"
    )

    answer.append(
        "### Core Difference\n\n"
        f"**{first['title']}**: {first['definition']}\n\n"
        f"**{second['title']}**: {second['definition']}"
    )

    answer.append(
        "### Comparison\n\n"
        "| Aspect | " +
        first["title"] +
        " | " +
        second["title"] +
        " |\n"
        "|---|---|---|\n"
        f"| Main idea | {first['definition']} | {second['definition']} |\n"
        f"| Why used | {first['why']} | {second['why']} |\n"
        f"| Example | {first['example']} | {second['example']} |"
    )

    answer.append(
        "### Easy Way to Remember\n\n"
        f"Think of **{first['title']}** as: "
        f"{first['visual']}\n\n"
        f"Think of **{second['title']}** as: "
        f"{second['visual']}"
    )

    answer.append(
        "### Summary\n\n"
        f"**{first['title']}** focuses on its own specific purpose, "
        f"while **{second['title']}** focuses on a different role. "
        f"Understanding both helps you see how they can be used "
        f"together in larger programs."
    )

    answer.append(
        "### Personalized Connection\n\n" +
        create_personalized_connection(
            interests,
            first["title"]
        )
    )

    answer.append(
        "### Learning Guidance\n\n" +
        level_note(level)
    )

    return "\n\n".join(answer)


# ============================================================
# NORMAL ANSWER BUILDER
# ============================================================

def build_answer(
    subject,
    knowledge_key,
    question_type,
    interests,
    level,
    style
):

    data = KNOWLEDGE[knowledge_key]

    answer = []

    answer.append(
        create_introduction(
            data["title"],
            style,
            level
        )
    )

    if question_type == "definition":

        answer.append(
            f"### What Is {data['title']}?\n\n"
            f"{data['definition']}"
        )

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            f"### Example\n\n"
            f"{data['example']}"
        )

        answer.append(
            f"### Visual Representation\n\n"
            f"{data['visual']}"
        )

        answer.append(
            f"### Code Example\n\n"
            f"```{code_language(data['code'])}\n{data['code']}\n```"
        )

        answer.append(
            "### Key Points\n\n" +
            "\n".join(
                f"- {point}"
                for point in data["advantages"]
            )
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    elif question_type == "how":

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            "### How It Works\n\n" +
            "\n".join(
                f"{index}. {step}"
                for index, step in enumerate(
                    data["steps"],
                    1
                )
            )
        )

        answer.append(
            f"### Example\n\n"
            f"{data['example']}"
        )

        answer.append(
            f"### Visual Representation\n\n"
            f"{data['visual']}"
        )

        answer.append(
            f"### Code Example\n\n"
            f"```{code_language(data['code'])}\n{data['code']}\n```"
        )

        answer.append(
            f"### Walkthrough\n\n"
            f"{data['walkthrough']}"
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    elif question_type == "why":

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            f"### Why Is It Used?\n\n"
            f"{data['why']}"
        )

        answer.append(
            f"### Example\n\n"
            f"{data['example']}"
        )

        answer.append(
            "### Advantages\n\n" +
            "\n".join(
                f"- {item}"
                for item in data["advantages"]
            )
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    elif question_type == "advantages":

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            "### Advantages\n\n" +
            "\n".join(
                f"- {item}"
                for item in data["advantages"]
            )
        )

        answer.append(
            f"### Example\n\n"
            f"{data['example']}"
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    elif question_type == "disadvantages":

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            "### Disadvantages\n\n" +
            "\n".join(
                f"- {item}"
                for item in data["disadvantages"]
            )
        )

        answer.append(
            f"### Example\n\n"
            f"{data['example']}"
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    elif question_type == "example":

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            f"### Example\n\n"
            f"{data['example']}"
        )

        answer.append(
            f"### Code Example\n\n"
            f"```{code_language(data['code'])}\n{data['code']}\n```"
        )

        answer.append(
            f"### Walkthrough\n\n"
            f"{data['walkthrough']}"
        )

        answer.append(
            f"### Visual Representation\n\n"
            f"{data['visual']}"
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    elif question_type == "code":

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            f"### Code Example\n\n"
            f"```{code_language(data['code'])}\n{data['code']}\n```"
        )

        answer.append(
            f"### Walkthrough\n\n"
            f"{data['walkthrough']}"
        )

        answer.append(
            f"### Visual Representation\n\n"
            f"{data['visual']}"
        )

        answer.append(
            "### Key Points\n\n" +
            "\n".join(
                f"- {point}"
                for point in data["advantages"]
            )
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    else:

        answer.append(
            f"### Explanation\n\n"
            f"{data['explanation']}"
        )

        answer.append(
            f"### Definition\n\n"
            f"{data['definition']}"
        )

        answer.append(
            "### Steps\n\n" +
            "\n".join(
                f"{index}. {step}"
                for index, step in enumerate(
                    data["steps"],
                    1
                )
            )
        )

        answer.append(
            f"### Example\n\n"
            f"{data['example']}"
        )

        answer.append(
            f"### Code Example\n\n"
            f"```{code_language(data['code'])}\n{data['code']}\n```"
        )

        answer.append(
            f"### Visual Representation\n\n"
            f"{data['visual']}"
        )

        answer.append(
            f"### Walkthrough\n\n"
            f"{data['walkthrough']}"
        )

        answer.append(
            f"### Summary\n\n"
            f"{data['definition']}"
        )

    answer.append(
        "### Personalized Connection\n\n" +
        create_personalized_connection(
            interests,
            data["title"]
        )
    )

    answer.append(
        "### Learning Guidance\n\n" +
        level_note(level)
    )

    return "\n\n".join(answer)


# ============================================================
# UNKNOWN TOPIC RESPONSE
# ============================================================

def unknown_topic_response(
    subject,
    question_type,
    interests,
    level,
    style
):

    # This generator only has templates for a few topics. It says so
    # plainly instead of inventing an answer; the evidence layer may
    # still have relevant passages, which the page lists separately.
    return (
        f"### {subject.title()}\n\n"
        f"The rule-based fallback generator has no built-in explanation "
        f"for **{subject}**, and it does not invent details to fill the gap.\n\n"
        f"A full answer needs the local language model, which is not "
        f"running right now. Any relevant reference passages from the "
        f"knowledge base are listed under *Evidence Nexora Found*."
    )


# ============================================================
# MAIN GENERATOR
# ============================================================

def generate_content(question, preferences=None):

    preferences = preferences or {}

    question = clean_text(question)

    level = preferences.get(
        "level",
        "beginner"
    )

    style = preferences.get(
        "style",
        "simple"
    )

    interests = preferences.get(
        "interests",
        []
    )

    if isinstance(interests, str):
        interests = [interests]

    # --------------------------------------------------------
    # QUESTION TYPE
    # --------------------------------------------------------

    question_type = detect_question_type(question)

    # --------------------------------------------------------
    # DIRECT TOPIC UNDERSTANDING
    # --------------------------------------------------------

    detected_topic = detect_topic_from_question(question)

    # --------------------------------------------------------
    # COMPARISON QUESTIONS
    # --------------------------------------------------------

    if question_type == "comparison":

        comparison_subjects = extract_comparison_subjects(
            question
        )

        if len(comparison_subjects) >= 2:

            first_key = comparison_subjects[0]
            second_key = comparison_subjects[1]

            content = build_comparison_answer(
                first_key,
                second_key,
                interests,
                level
            )

            return {
                "success": True,
                "knowledge_available": True,
                "content": content,
                "topic": (
                    KNOWLEDGE[first_key]["title"]
                    + " vs "
                    + KNOWLEDGE[second_key]["title"]
                ),
                "level": level,
                "style": style,
                "interests": interests,
                "question_type": question_type
            }

    # --------------------------------------------------------
    # NORMAL QUESTIONS
    # --------------------------------------------------------

    if detected_topic:

        knowledge_key = detected_topic

        subject = KNOWLEDGE[
            knowledge_key
        ]["title"]

    else:

        subject = extract_subject(question)

        knowledge_key = find_knowledge(subject)

    # --------------------------------------------------------
    # UNKNOWN TOPIC
    # --------------------------------------------------------

    if not knowledge_key:

        return {
            "success": True,
            "knowledge_available": False,
            "content": unknown_topic_response(
                subject,
                question_type,
                interests,
                level,
                style
            ),
            "topic": subject,
            "level": level,
            "style": style,
            "interests": interests,
            "question_type": question_type
        }

    # --------------------------------------------------------
    # GENERATE CONTENT
    # --------------------------------------------------------

    content = build_answer(
        subject,
        knowledge_key,
        question_type,
        interests,
        level,
        style
    )

    return {
        "success": True,
        "knowledge_available": True,
        "content": content,
        "topic": KNOWLEDGE[
            knowledge_key
        ]["title"],
        "level": level,
        "style": style,
        "interests": interests,
        "question_type": question_type
    }