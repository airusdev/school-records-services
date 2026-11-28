from contextlib import asynccontextmanager
from decouple import config
import asyncpg
from fastapi import FastAPI, status, Depends, Request, HTTPException
from pydantic import BaseModel, StrictInt, field_validator
import re

DB_USER = config("DB_USER")
DB_PASS = config("DB_PASSWORD")
DB_NAME = config("DB_NAME")
DB_PORT = config("DB_PORT", cast=int)
DB_HOST = config("DB_HOST")

DB_URL = f"postgres://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

class AcquireStudentName(BaseModel):
    student_name: str

    @field_validator("student_name")
    def validate_name(cls, value):
        if not re.match(r"^[a-zA-Z\s]+$", value):
            raise ValueError("Name can only contain letters and spaces.")
        if len(value) <= 1:
            raise ValueError("Name must be longer than 2 letters.")
        return value.upper().strip()

class AcquireCourseName(BaseModel):
    course_name: str

    @field_validator("course_name")
    def validate_course(cls, value):
        if len(value) < 1 or len(value) > 10:
            raise ValueError("Degree abbreviation must be 2 to 10 characters long, using only letters and up to one hyphen (e.g., BSCS or BTVTEd-GFD).")
        if not re.match(r"^(?=.{2,10}$)[A-Za-z]+(?:-[A-Za-z]+)?$", value):
            raise ValueError("Degree abbreviation must be 2 to 10 characters long using only letters and up to one hyphen")
        return value.upper().strip()

# set up a connection pool
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await asyncpg.create_pool(
        dsn=DB_URL,
        min_size = 5,
        max_size = 20,
        max_inactive_connection_lifetime=300.0,
        command_timeout=30.0
    )
    yield
    await app.state.pool.close()

app = FastAPI(lifespan=lifespan)

async def get_connection(request: Request):
    pool = request.app.state.pool
    async with pool.acquire(timeout=5.0) as conn:
        yield conn


# students
@app.get("/")
async def welcome_user():
    return {"message": "Welcome, user!"}

@app.get("/students")
async def list_students(conn: asyncpg.Connection = Depends(get_connection)):
    rows = await conn.fetch(
        'SELECT * FROM students'
    )

    if not rows:
        raise HTTPException(status_code=404, details=f"Table: 'students' does not exist.")
    elif rows == []:
        raise HTTPException(status_code=204, details=f"Table exists however data does not exist yet.")

    return rows

@app.get("/students/{stud_id}")
async def get_student(stud_id: int, conn: asyncpg.Connection = Depends(get_connection)):
    if stud_id <= 0:
        raise HTTPException(status_code=400, detail=f"Student ID: {stud_id} must be greater than or equal to 1")

    row = await conn.fetchrow(
        'SELECT * FROM students WHERE student_id = $1',
        stud_id
    )

    if not row:
        raise HTTPException(status_code=404, detail=f"Student ID: {stud_id} does not exist")

    return {"message": "Student acquired!", "student": row}

@app.post("/students", status_code=status.HTTP_201_CREATED)
async def input_student(stud: AcquireStudentName, conn: asyncpg.Connection = Depends(get_connection)):
    await conn.fetchrow(
        """INSERT INTO students (student_name)
        VALUES ($1)""",
        stud.student_name
    )

    return {"message": "Student added!", "student": stud}

@app.delete("/students/{stud_id}")
async def delete_student(stud_id: int, conn: asyncpg.Connection = Depends(get_connection)):
    if stud_id <= 0:
        raise HTTPException(status_code=400, detail=f"Student ID must be greater than 0.")

    exists = await conn.fetchval(
        'SELECT COUNT(*) FROM students WHERE student_id = $1',
        stud_id
    )

    if exists == 0:
        raise HTTPException(status_code=404, detail=f"Student ID: {stud_id} have already been removed or does not exist")
   
    await conn.fetchrow(
        'DELETE FROM students WHERE student_id = $1',
        stud_id
    )

    return {"message": "Deleted student!", "Student ID": stud_id}

@app.patch("/students/{stud_id}")
async def edit_student(stud_id: int, name: AcquireStudentName, conn: asyncpg.Connection = Depends(get_connection)):
    if stud_id <= 0:
        raise HTTPException(status_code=400, detail=f"Student ID: {stud_id} must be greater than 0")

    exists = await conn.fetchval(
        'SELECT COUNT(*) FROM students WHERE student_id = $1',
        stud_id
    )
    if exists == 0:
        raise HTTPException(status_code=404, detail=f"Student ID: {stud_id} does not exist")
   
    await conn.fetchrow(
        """UPDATE students
        SET student_name = $1
        WHERE student_id = $2""",
        name.student_name,
        stud_id
    )
    
    return {"message": "Student updated!", "student": {f"Student ID: {stud_id}": name.student_name}}

    
# courses
@app.get("/courses")
async def list_courses(conn: asyncpg.Connection = Depends(get_connection)):
    rows = await conn.fetch(
        'SELECT * FROM courses'
    )
    
    if not rows:
        raise HTTPException(status_code=404, detail=f"Table: `courses` may have been deleted or removed")
    elif rows == []:
        raise HTTPException(status_code=204, detail=f"Table: `courses` exist but there is no data to return")
    
    return rows

@app.get("/courses/{course_id}")
async def get_course(course_id: int, conn: asyncpg.Connection = Depends(get_connection)):
    """
    1. check if student_id is valid (should be greater than 0)
    2. check if student_id exists in the database
    3. return an error if not
    4. return the student
    """

    if course_id <= 0:
        raise HTTPException(status_code=400, detail=f"Course ID: {course_id} must be greater than 0")
    
    row = await conn.fetchrow(
        'SELECT * FROM courses WHERE course_id = $1',
        course_id     
    )
    
    if not row:
        raise HTTPException(status_code=404, detail=f"Student ID: {course_id} does not exist")

    return {"message": "Course acquired!", "course": row}

@app.post("/courses")
async def add_course(course_id: int, name: AcquireCourseName, course_capacity: int, course_taker: int, conn: asyncpg.Connection = Depends(get_connection)):
    add_course_errors = []
    
    if course_id <= 0:
        add_course_errors.append(f"Course ID: {course_id} must be greater than 0")
    if course_taker > course_capacity:
        add_course_errors.append("Course taker must be less than course capacity!")
    if course_taker < 0 or course_capacity < 0:
        add_course_errors.append(f"Course taker and course capacity must be greater than or equal to 1.")
    
    if add_course_errors:
        raise HTTPException(status_code=400, detail=add_course_errors) 
    
    row = await conn.fetchval(
        """SELECT COUNT(*)
        FROM courses
        WHERE course_id = $1
        """,
        course_id
    )
    
    # check if course_id is taken already
    if row > 0:
        raise HTTPException(status_code=409, detail=f"Course ID: {course_id} already exists")
    
    # check if the name of the course name already exists
    course_row = await conn.fetchval(
        'SELECT COUNT(*) FROM courses WHERE course_name = $1',
        name.course_name
    )
    if course_row > 0:
        raise HTTPException(status_code=409, detail=f"Course name: `{name.course_name}` already exists!") 
    
    await conn.fetchrow(
        """INSERT INTO courses (course_name, course_capacity, course_takers)
        VALUES ($1, $2, $3)""",
        name.course_name, course_capacity, course_taker
    )
    
    return {"message": "Course added!", "course": {"course_id": course_id, "course_name": name.course_name, "course_capacity": course_capacity, "course_takers": course_taker}}
    
@app.delete("/courses/{course_id}")
async def delete_course(course_id: int, conn: asyncpg.Connection = Depends(get_connection)):
    if course_id <= 0: 
        raise HTTPException(status_code=400, detail=f"Course ID: {course_id} should be greater than 0")

    exists = await conn.fetchval(
        "SELECT COUNT(*) FROM courses WHERE course_id = $1",
        course_id
    )
    
    if exists == 0:
        raise HTTPException(status_code=404, detail=f"Course ID: `{course_id}` does not exist")
    
    await conn.fetchrow(
        """DELETE FROM courses
        WHERE course_id = $1""",
        course_id
    )
    
    return {"message": "Deleted course!", "Course ID": course_id}
